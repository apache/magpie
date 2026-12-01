<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-via-forwarder — a bot or tool credit

From Step 2, when `credit-kind` prints `kind: tool`.

The policy decides whether the credit is recorded with `type: "tool"` in the CVE record (when the name matches `*-ai` / `*-bot` / `*-agent` / `*-gpt` / a known scanner) and whether the parent's receipt-of-confirmation draft folds in the *"if a human was behind the tool, please pass back their preferred attribution"* line.
Per the [question-vs-confirmation distinction](../../../../docs/security/forwarder-routing-policy.md#negative-space--do-not-relay) in the forwarder-routing policy, the standalone bot-credit *confirmation* draft is suppressed in via-forwarder mode — only the initial question folds in.
