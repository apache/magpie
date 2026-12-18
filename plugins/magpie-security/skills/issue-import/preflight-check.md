<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import — pre-flight check

## Step 0 — Pre-flight check

**Security draft recipients.** Run the shared
[security draft CC resolution](../../../../tools/mail-source/contract.md#security-draft-cc-resolution)
before mail probes or draft proposals. Keep `security_cc`, `cc_fallback`
and `security_bcc` (the private list, Bcc only, when there is no dedicated
security list) in the observed-state bag; a missing address blocks drafting, while
read-only work remains subject to its own prerequisites.

Before touching any candidate thread, verify:

1. **Mail-source backends from `<project-config>/project.md → Mail sources` are available.**
   Probe each declared backend and apply the resolution rule per [`backends/mail-source-probe.md`](backends/mail-source-probe.md):
   a `mandatory: yes` backend that fails stops the run;
   a `mandatory: no` one degrades, and a step left without a provider for its operation hands back to the user.
2. **`gh` is authenticated and has access.** Run
   `gh api repos/<tracker> --jq .name`; if it errors
   (401, 403, 404), stop and tell the user to log in with
   `gh auth login` or get added to `<tracker>`.
3. **(Reference adopter.)** Both `gmail` and `ponymail` are `mandatory: yes` ([what that means](backends/mail-source-probe.md#step-0-item-3--the-reference-adopter)).
4. **Privacy-LLM contract.** Run `uv run --project <framework>/tools/privacy-llm/checker privacy-llm-check`; a non-zero exit is a hard stop.
   Fetch the collaborator list once, `gh api repos/<tracker>/collaborators --jq '.[].login'`, into the observed-state bag (Step 2-bis and Step 4 reuse it),
   and check the rest per [`outcomes/redact-before-extract.md`](outcomes/redact-before-extract.md#step-0-item-4--the-gate-and-what-it-loads).
5. **Disclosure governance.** Run `<sm> governance --config <project-config>/security-intake-config.md`
   and keep `reporter_acknowledgement_model` (`manual` | `auto` | `none`) and `window_days` in the observed-state bag for Step 7.
   A missing file or block is **not** a stop condition: the tool prints the ASF defaults, `manual` and 90, and names any unusable value in `warnings`.

A failed `mandatory: yes` backend, `gh` check or privacy-LLM gate is a hard stop:
carrying on would leave half-built state (a draft on the wrong thread, a tracker without a receipt),
and the redactor's mapping store and the collaborator list are load-bearing for every later body read.
`mandatory: no` backends degrade quietly.
