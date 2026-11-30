<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-sync — Step 1c — credit policies for an extracted credit

Part of Step 1c item 6 in [`gather.md`](gather.md), read before proposing a credit string extracted from the reporter's messages.

**Apply the [bot/AI credit policy](../../../../tools/cve-tool-vulnogram/bot-credits-policy.md) to the extracted credit string** before proposing the update.
If the handle matches the bot detection rule (`*[bot]` suffix, known-bot list, `*-bot`/`*-ai`/`*-agent`/`*-gpt` suffix patterns),
propose landing the credit anyway — the CVE JSON generator emits it with `type: "tool"` per the policy's finder-side rule.
Surface *"credited as tool: `<handle>` (matches bot policy — `<which rule fired>`)"* in Step 2
**and propose a Gmail draft on the reporter's thread** per the policy's *clarification-reply* step,
asking whether a human behind the bot/AI handle should **additionally** be credited as finder (the tool credit stands regardless of the reply).
The user can override the routing per the policy doc.
Service-sender addresses (noreply / relays) are still suppressed from the field: they are routing artefacts, not identities.

**Then apply the [finder-credit policy](../../../../tools/cve-tool-vulnogram/finder-credit-policy.md)**, which decides whether the credit is earned at all:
a report that arrived after a public fix PR was already *opened* earns no `finder` credit (Rule 1, with its four exceptions),
and where there is no finder to name, the field is left empty rather than set to `anonymous` (Rule 2).
