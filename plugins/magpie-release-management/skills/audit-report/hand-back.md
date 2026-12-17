<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-audit-report — hand-back artefact

## Step 4 — Hand-back artefact

The AI-driven part ends with a hand-back artefact containing:

- **Release identifier** — `<product-name> <version>`.
- **Audit record** — the confirmed markdown, ready to review in the PR.
- **PR URL** — the audit-log PR if opened, or `"not yet opened"`.
- **Missing fields** — list of fields that could not be populated, with a note to update the record manually once data is available.
- **Schema violations** — list of required fields (per `audit-record-schema.md`) that are `MISSING`; empty when the record is complete.
  A non-empty list means the RM should consider gathering the missing data before the audit log is considered authoritative.
- **Redacted fields** — list of fields excluded with reasons.
- **Injection flag** — whether a prompt-injection attempt was detected.
