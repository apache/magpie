<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-triage — confirm with the user

## Step 5 — Confirm with the user

This is the **single human checkpoint**: Step 6 then runs without further prompts.

Present every proposal as a numbered item, grouped by class, under the informational *"Pre-flight skipped (awaiting reaction)"* group (one line per skipped tracker: proposal date, rule; no decision asked).
An explicitly-numbered tracker in `preflight`'s `explicit_notes` is proposed as usual, noting it already carries an unanswered proposal from `<date>`.
Accept `all` (post every proposal as drafted) or `1,3,5` (only those items);
`NN:edit <freeform>` (*"swap the @-mention to @other-person"*) and `NN:downgrade <CLASS>` / `NN:upgrade <CLASS>` (another of the six classes), each re-drafted and re-confirmed;
`NN:skip` (no comment); `NN:fast-track` / `NN:propose` for fast-track candidates; `force-triage <N>` (run Steps 2–4 for a pre-flight-skipped tracker and re-present it next turn); `none` / `cancel` (bail entirely).

Parse the reply with `<sm> parse-reply` (`{reply, items, skipped_trackers, fast_track_items}`): post `post_now` (and `fast_track_now`, per [`fast-track.md`](fast-track.md)), re-draft and re-present `redraft_items`, run Steps 2–4 for `force_triage`.
Never assume confirmation: on `ambiguous` nothing posts; ask again about its `ambiguous_tokens` and `ambiguous_items`.
