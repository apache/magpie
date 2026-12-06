<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-via-forwarder — hand-back schema

## Step 4 — Hand back to parent skill

Return a structured result the parent skill folds into its proposal:

```yaml
sub_skill_applied: true | false
match:
  adapter_name: <string>         # e.g. "asf-security" — recap only
  preamble_snippet: <string>     # first ~80 chars of matched preamble
  sender_pattern_matched: <string>
credit:
  name: <string>                 # empty when adapter returned null
  kind: human | tool | service | unknown
  raw_string: <string>
routing:
  to_recipients: [<string>, ...]
  addressing_block: <string>     # paste-ready, ready to attach to draft
  question_mode: true | false
warnings:
  - <one-line warning>           # e.g. "matched sender is on collaborator list", or a single-signal partial match
notes:
  - <one-line informational>     # e.g. "credit unknown — confirm before draft"
```

When `sub_skill_applied: false`, the other fields are empty / `null`; the parent proceeds with its direct-reporter classification for the candidate.

The parent skill is responsible for:

- folding the `match` block into its proposal so the user sees *"matched as relay via adapter `<name>` — preamble: `<snippet>`"*;
- showing `credit.name` and `credit.raw_string` to the user as the **proposed** *Reporter credited as* value, and writing it to the tracker only after the user explicitly confirms that value (a default *"go"* on the import leaves the field `_No response_`);
- assembling the Gmail draft from `routing.to_recipients`, `routing.addressing_block`, and the appropriate canned-response body, using `routing.question_mode` to decide whether to fold the credit-preference question in;
- posting the relayed report as [reporter-material comments](../issue-import/attachments.md#reporter-material-comments), as for a direct report:
  the original reporter's full text as the relay carries it (not only the forwarder's summary or preamble), the relay's attachments, and the reporter's text from the external reference when the parent can read it (a GHSA description through `advisory-view`);
  `source` names the reporter and the forwarder (*"Report from `<credit.name>` relayed by `<adapter_name>`"*), and everything this sub-skill extracted stays as private there as here;
- surfacing every `warning` inline in the proposal — the user decides whether a warning blocks confirmation;
- recording the matched adapter name in the tracker's status-rollup entry per [`tools/github/status-rollup.md`](../../../../tools/github/status-rollup.md), so a future sync pass knows the tracker is in via-forwarder mode without re-detecting.

Hand-back is the only output of this sub-skill: no console recap (the parent's recap includes this sub-skill's contribution), no `gh` call against the tracker, no Gmail draft.
