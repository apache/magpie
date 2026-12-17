<!-- SPDX-License-Identifier: Apache-2.0 -->
# Identity-map pane hand-off (optional mod integration)

When the `magpie-contributor-growth` Claude Code mod is enabled,
`/magpie-identity-map` opens a pane that lets the maintainer curate the Step 2b rows.
The skill and the pane share two files in the working directory.
Both are optional: without the mod, skip this file and use the text table.

## Queue file — the skill writes it

Before asking for confirmation, write `.magpie-identity-map-queue.json`:

```json
{
  "githubHandle": "<handle>",
  "displayName": "<name>",
  "context": "standalone | onboarding | nomination",
  "notSearched": ["<source and reason>"],
  "rows": [
    {
      "channel": "<channel>",
      "handle": "<handle on that channel>",
      "source": "<where it was found>",
      "grade": "verified | self-declared | name-match | unknown",
      "candidates": ["<option>", "<option>"],
      "selectedCandidate": "<one of candidates>",
      "decision": "accept | edit | reject | ask-contributor | leave-unknown"
    }
  ]
}
```

- `candidates` is a list of strings, used by `name-match` rows; `selectedCandidate` is the one currently picked, and must be one of them.
- `decision` is the Step 2b default for the row; in `nomination` context the pane turns `ask-contributor` into `leave-unknown`.
- The pane reads at most 30 rows and drops a row without a `channel`.

## Action file — the pane writes it

On submit the pane writes `.magpie-identity-map-action.json`:

```json
{
  "version": 1,
  "githubHandle": "<handle>",
  "context": "standalone | onboarding | nomination",
  "decisions": [
    {
      "channel": "<channel>",
      "grade": "verified | self-declared | name-match | unknown",
      "decision": "accept | edit | reject | ask-contributor | leave-unknown",
      "handle": "<the row's handle, or the picked candidate on a name-match row>"
    }
  ]
}
```

Use it only when `version` is `1`, `githubHandle` and `context` match the current run,
every `channel` is a row of the queue you wrote, and every `decision` is one of the values above.
Otherwise ignore the file and say so.

A valid file only pre-selects the decisions in the Step 2b table:
show the table with them and still require the maintainer's explicit confirmation before Step 2c.
An `edit` decision still needs the corrected handle from the maintainer.

## Clean-up

Delete both files when the maintainer cancels and after the run completes.
