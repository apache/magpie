<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-sync — pre-flight check

## Step 0 — Pre-flight check

**Security draft recipients.** Run the shared
[security draft CC resolution](../../../../tools/mail-source/contract.md#security-draft-cc-resolution)
before mail probes or draft proposals. Keep `security_cc`, `cc_fallback`
and `security_bcc` (the private list, Bcc only, when there is no dedicated
security list) in the observed-state bag; a missing address blocks drafting, while
read-only work remains subject to its own prerequisites.
`<sm> security-cc` (the `project`, `organization` and `framework_defaults` layers, `existing_cc`) applies the rule and prints both, the warning and the CC array.

Before reading any tracker state, verify:

1. **Mail-source backends per `<project-config>/project.md → Mail sources` are available**:
   run each declared backend's health probe (per its adapter doc), record the result in the observed-state bag,
   and apply the [contract's resolution rule](../../../../tools/mail-source/contract.md#resolution-rule--which-backend-runs-an-operation) to pick the backend for each op.
   An unavailable `mandatory: yes` backend is a **hard stop**; `mandatory: no` backends degrade quietly and their ops are skipped.
2. **`gh` is authenticated** with access to `<tracker>`:
   `gh api repos/<tracker> --jq .name` must return `<tracker>`; a 401/403/404 means `gh auth login` or collaborator access is missing.
3. **PonyMail MCP status.** Three-outcome gate (hard stop when `ponymail` is `mandatory: yes`): [`mail-preflight.md`](mail-preflight.md).
4. **Selector resolves to a concrete issue (or set of issues)**:
   if `sync NNN` names a number that does not exist in `<tracker>`, stop before Step 1 and ask which issue the user meant.
5. **Privacy-LLM contract.** This skill reads `<security-list>` bodies (third-party PII) and may read <governance-body>-private lists:
   run `uv run --project <framework>/tools/privacy-llm/checker privacy-llm-check --reads-private-list`; a non-zero exit is a hard stop.
   Then the rest of [the privacy-LLM pre-flight](../../../../tools/privacy-llm/wiring.md#step-0--pre-flight).
   Step 1 body reads follow its [redact-after-fetch protocol](../../../../tools/privacy-llm/wiring.md#redact-after-fetch-protocol),
   and a Step 4 draft that names a third party its [reveal-before-send protocol](../../../../tools/privacy-llm/wiring.md#reveal-before-send-protocol).

6. **Disclosure governance.** Load `window_days`, `grace_period_days` and `pre_announce_distributors` from the `disclosure_governance` block of
   `<project-config>/security-intake-config.md` into the observed-state bag: Step 1a's overdue and grace checks and Step 2b's distributor pre-announcement read them.
   A missing file, block or key is **not** a stop: the defaults are 90, 14 and `false`, which `<sm>` also applies.

If any check fails, stop and surface what is missing; only the degradations items 1, 3 and 6 allow (a `mandatory: no` backend, a missing `security-intake-config.md`) let the run continue.
Do **not** proceed to Step 1 on a partial setup: the observations, and the proposals built on them, would be wrong.
