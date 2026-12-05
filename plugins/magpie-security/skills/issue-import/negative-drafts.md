<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import — negative-response drafts

Read from [Step 5](screening-and-proposal.md#step-5--propose-the-imports) before proposing any negative-response draft: a `fix-already-public` reply, a `reject-with-canned` reply, or the canned reply for an `automated-scanner`, `consolidated-multi-issue`, `media-request` or `cross-thread-followup` candidate.

## fix-already-public reply shape

For each `fix-already-public` candidate, propose the draft
`security-management issue-import render-fix-public-reply` prints
([`tools/security-management`](../../../../tools/security-management/README.md)):
write `upstream`, `security_list` and the Step 2c match's `prs[]` (`number`, `author`, `state`, `date`) to a file with the Write tool and pass it as `--input`.
The reply thanks the reporter for using `<security-list>`, links each PR with its author and *"merged on"* / *"opened on"* date,
says that per policy no finder is added when the fix was already public at the time of report,
and asks the reporter to verify the PR and reply on the thread with a failing reproduction if they still see the issue.
If Step 2c surfaced multiple candidate PRs and the user has not narrowed to one,
list each PR on its own line and ask the user to pick (or keep all if each covers a different aspect of the report).

This reply is the **disposition** for `fix-already-public` candidates — no tracker is created, no internal ticket opened.
The audit trail is the `<security-list>` thread (the report + this reply).
If the reporter pushes back that the PR does not fix it,
their reply resurfaces in the next run and the candidate is re-classified as a regular `Report`.

**Reporter credit field.** The policy from
[`security-issue-import-from-pr`](../issue-import-from-pr/SKILL.md#reporter-credit-policy-for-public-pr-imports)
applies symmetrically: no finder credit for a report that arrived after the fix went public.
The user can override in Step 6 for a project-specific reason
(e.g. the reporter privately spotted the issue before the unrelated PR landed).

## Canned-response discipline for negative-response drafts

When the proposed disposition is a negative response — any of the
`NN:reject-with-canned`, `automated-scanner`, `consolidated-multi-issue`, `media-request`, `cross-thread-followup` paths —
**strongly prefer the canned response verbatim** over fresh prose.
The library in [`canned-responses.md`](../../../../<project-config>/canned-responses.md) is wording the team has iterated on;
a fresh draft that says "roughly the same thing" re-introduces ambiguities the canned version already ironed out.

**Pick the single canned response that best matches** the candidate's shape.
Name it in the proposal by its exact section heading in `canned-responses.md`
(e.g. *"When someone claims Dag author-provided 'user input' is dangerous"*).
When Step 2b surfaced a precedent, the canned response the team used last time is the strong default;
deviate only for a specific, defensible reason.

**Use the canned body verbatim** except for the SCREAMING_SNAKE_CASE placeholders (reporter name, CVE ID, PR URL, etc.).
Do not paraphrase, reorder or "polish" it;
wording changes belong in `canned-responses.md` via a separate commit, not in a one-off draft.

**Add an inline augmentation only when** the canned response has a
specific ambiguity in the context of *this* report that a typical
reader would plausibly misread — for example:

- the canned response assumes the reporter's claim is X but the report actually claims X' (a stricter variant);
  the augmentation clarifies which variant the reply addresses;
- the reporter pre-empted the standard Security Model argument by citing a specific sentence from the model;
  the augmentation quotes that sentence and explains why the canned response still applies;
- the Step 2b precedent showed a prior reporter pushing back on ambiguity Y, and the current report carries Y too;
  the augmentation pre-empts Y.

**Clearly mark the augmentation** as a distinct inline block the reviewer can strip cleanly:
insert a `> **[Inline addition for this report]** <augmentation text>` block at the point where the canned wording is ambiguous,
leaving the surrounding canned text untouched.
The reviewer must see at a glance which sentences are canned,
and be able to delete the augmentation without leaving a grammatical orphan.
The label is for the proposal only: `<sm> check-draft` removes it before the draft is created, and refuses a body that still carries any template marker.

**Coherence check before presenting the draft.** Re-read the proposed reply as the reporter would, with the report beside it.
Verify:

- the draft accurately characterises **this** report — e.g. do not claim "this requires Dag-author privileges"
  when the reporter described an unauthenticated attack;
  do not say "the behaviour is documented here" when the linked docs describe a different scenario;
  do not cite a Security Model chapter that does not cover the reporter's claim;
- the canned body and the augmentation (if any) do not contradict each other —
  a canned "we will not be issuing a CVE" paragraph next to an augmentation saying "we plan to publish an advisory" is the failure mode;
- the tone stays polite-but-firm (see AGENTS.md) throughout; augmentations must not drift into hedging or apology;
- every placeholder has been filled in (no literal `CVE_ID`/`PR_URL`/`REPORTER_NAME` tokens left behind);
- every artefact URL the draft cites exists and says what the draft claims — a dead link or a misrepresented doc is worse than no link.

If the coherence check surfaces **any** contradiction, mismatch, or shaky claim, fix it before surfacing the draft in the proposal.
