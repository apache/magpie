<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Delivery — `vote_backend = atr`

The drafted subject + body go to the ATR platform, which *sends* the `[VOTE]` to `<vote_list>` and *tabulates* replies.
The skill still sends nothing: the Step 2 render's `atr_vote_command` is a paste-ready `atr vote start` command for the RM to run under their own ATR credentials
(`-m <vote_list>`, `--duration <vote_window_hours>`, the final subject, `--body-file <atr_body_file>`, `--revision <rev>`, and `--no-auto-publish`, which is REQUIRED: ATR must not publish when the vote passes, because promotion is a separate step (ATR Finish under `release_dist_backend = atr`, the dist backend under the hybrid)).
`<atr-project>` is `atr_project`, or the `<project>` slug when unset.
Verb and flag names may shift between ATR releases; tell the RM to confirm them with `atr vote start --help`,
and to acknowledge any concern-group keys `atr check concerns <atr-project> <version>` lists with `--concerns-noted`.

The project's own vote email is kept: the render fills the body from the default or project template (including the `How to verify this candidate` section) and supplies it to ATR rather than letting ATR's fixed project template replace it.
It fills the ATR vote page (`https://<host>/vote/<atr_project>/<version>`) and file manifest (`https://<host>/manifest/<atr_project>/<version>/<revision>`) links itself, and refuses any body that still carries an unfilled `<...>` placeholder or `{{...}}` ATR variable, because `--body-file` is sent verbatim.
The instructions in the body follow the ATR project's vote mode: `email` (replies to the thread count, or votes on the vote page) or `trusted` / streamlined (binding votes must be cast in ATR).
Read `policy_vote_mode` from the ATR project policy and pass `--atr-vote-mode`, and pass the revision under vote with `--atr-revision`; the render does not invent either.

Save the render's `atr_vote_body` to `atr_body_file` (default `<scratch>/atr-vote-body.txt`) before the RM runs `atr_vote_command`.
`atr_vote_body` is the rendered body without the `To:` / `Subject:` header block; those values are carried by the command's `-m` and `--subject` flags.
Under the hybrid (`release_dist_backend = svnpubsub`), the `<staging_url>` in the body still points at the dist backend's download location (e.g. `dist/dev/<project>/…`), so voters fetch the canonical artefacts even though ATR drives the thread;
the verify section carries the *ATR check results for this candidate* line with the ATR vote page link.

This is a proposal like the email: present it and get RM confirmation before it is run.
Posting the `[VOTE]` is a state change the RM performs, never the skill.
