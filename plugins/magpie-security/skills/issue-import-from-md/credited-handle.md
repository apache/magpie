<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-md — a finding with a `credited_handle`

From Step 3b, when the parsed finding carries a `credited_handle`:
apply the [bot/AI credit policy](../../../../tools/cve-tool-vulnogram/bot-credits-policy.md)
and, when it fires, pass the handle and surface *"credited as tool: `<handle>` (matches bot policy — `<rule>`)"*; `reporter_credit_is_bot` confirms the match.
