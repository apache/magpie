<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-via-forwarder — route reporter-facing drafts

## Step 3 — Route reporter-facing drafts

Name the milestone the draft is for — `receipt`, `accepted-valid`, `assessed-invalid`, `advisory-sent`, `info-requested`, `cve-allocated`,
or the do-not-relay `workflow-status`, `credit-confirmation`, `reviewer-comment`, `sync-rollup` — and write the matched adapter's `forwarders.<name>` block to `<scratch>/fwd-adapter.json`:

```bash
uvx --from <framework>/tools/security-management security-management issue-import-via-forwarder route --mode <mode> --milestone <kind> --adapter <scratch>/fwd-adapter.json
```

It prints the components ([what each is](outcomes/route.md)):

1. **`to_recipients`** — the first of the adapter's `contact_handle`s (the rest in `fallback_recipients`); surface the chosen handle in the recap.
2. **`addressing_block_emitted`** — whether to render the adapter's `reporter_addressing_block()` around the parent's `inner_body` and `links`, never modifying the inner content.
   Its `forwarder_first_name` and `reporter_first_name` come from `<sm> first-name --input <file>` (the handle's profile name, and the Step 2 credit); `first_name: null` means the adapter's generic salutation.
3. **`question_mode`** — the adapter's `via_forwarder_question_mode`: fold the credit-preference question into this draft when `true`, a separate back-channel draft when `false`.

The skill **does not create the draft itself** — the parent owns the `create_draft` call against the mail-source backend per [`tools/gmail/draft-backends.md`](../../../../tools/gmail/draft-backends.md).

**Negative-space rule** — drafts produced via this routing must never include the items the forwarder-routing policy classifies as *do-not-relay*
([`docs/security/forwarder-routing-policy.md` § Negative space — DO NOT relay](../../../../docs/security/forwarder-routing-policy.md#negative-space--do-not-relay)).
On `mode = sync` with a do-not-relay milestone, `route` prints `negative_space_suppressed: true`, empty `to_recipients` and no addressing block; the parent then skips the draft for that milestone.
