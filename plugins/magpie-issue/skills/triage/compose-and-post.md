<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Compose, confirm, and post the proposal comment

Companion to [`SKILL.md`](SKILL.md). Elaboration for Steps 4-6:
composing the proposal comment (comment shape, `@`-mention routing, and
the coherence self-check) and posting sequentially via the tracker's
write API; the Step 5 confirmation gate lives in `SKILL.md`.

## Step 4 — Compose proposal comment

For each classified issue, compose **exactly one** comment. The
shape is:

```markdown
**Triage proposal**

<One-paragraph technical summary in the triager's own words —
not a copy of the report body. Cites the specific code location
and the documented behaviour, links to comparable issues when
applicable.>

**Proposed disposition: <CLASS>.**

<Rationale sentence — what evidence supports the class.>

<Fix-shape or action sentence — for BUG / FEATURE-REQUEST: what
would the fix look like, in one or two sentences. For NEEDS-INFO:
the specific information needed. For INVALID / DUPLICATE /
ALREADY-FIXED: the *why not* or *where it lives now* framing.>

<Optional Action items: numbered list when there's more than one
concrete thing the team needs to decide; otherwise a single
sentence.>

@<handle-1> @<handle-2> — <a specific question the @-mentioned
people are best placed to answer>?
```

### `@`-mention routing

The skill picks **2–3 maintainer handles** per comment from the
roster cached in Step 0. The picking heuristic:

1. **Component-based** — issues labelled `component:scheduler`
   (or analogous) route to the maintainers of that component per
   [`<project-config>/release-trains.md`](../../../magpie-setup/templates/release-trains.md).
2. **Topic-specific override** — if the issue is a variant of a
   recently-discussed issue, also tag the handle of whoever owned
   that prior discussion.
3. **Never tag the triager themselves** — drop their handle from
   the routing set before composition.
4. **Never tag the entire roster** — 12+ handles trains the team
   to ignore the pings. Cap at 3 per comment.

If the roster file is missing or has no roster for the relevant
component, the skill stops and asks the user to populate it rather
than guess.

### Coherence self-check before presenting the draft

Re-read the draft once with the report's text beside it. Verify:

- the draft accurately characterises **this** issue (not a sibling
  the triager happened to be thinking about);
- every cited code location, commit SHA, or sibling-issue link
  was verified in Step 2 — no hallucinated identifiers;
- the link-form self-check passes — every issue reference uses
  the project's `issue_url_template`;
- the canned-response name (if `NEEDS-INFO`) matches a real
  heading in
  [`<project-config>/canned-responses.md`](../../../magpie-setup/templates/canned-responses.md);
- the linked sibling issue (if `DUPLICATE`) is open or closed
  appropriately for the proposed merge direction;
- for `ALREADY-FIXED`, the fixing revision appears in Step 2's
  `magpie-vcs log` results for the cited path.
  An issue-key match alone is insufficient.

A draft that fails the self-check is rewritten before being
shown to the user, not surfaced as a half-baked proposal.

## Step 6 — Post sequentially

The confirmation gate (the reply vocabulary and the
never-assume-confirmation rule) lives in `SKILL.md` Step 5; this file
covers the posting elaboration.

<!-- BEGIN MAGPIE BLOCK: write-lock-detail — generated from tools/dev/blocks/write-lock-detail.md -->

**Write lock (one write phase per skill per repository).** The skill's read
and classify steps have no side effects and may overlap with any other
run. Posting does: two overlapping runs of this skill over the same
repository post the same comment or label twice, which is what makes
contributors distrust the bot. So before the first write of the write step,
take the skill's write lock:

```bash
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock acquire issue-triage --repo <upstream> --note "<selector or pool summary>"
```

The lock runs inside the sandbox, which cannot read `~/.claude/magpie/`, so it
starts from the readable copy the `magpie-vetted-ops` plugin keeps. In a
framework checkout or a pinned snapshot, name that tree's own `tools/skill-lock`
after `--from` instead, here and in the release below.

- Exit `0` (`status: acquired`): proceed. Keep the `token` from the JSON
  result for the release below. Then, **just before each write, re-read
  that item** and skip it if this skill's marker (its proposal comment or
  label) landed after your classify read: a run that classified before
  another run posted can reach its write step after that run released
  the lock. List skipped items in the recap as already handled.
- Exit `3` (`status: already_running`): **stop here and post nothing.**
  Show the maintainer the `holder` record (started, expires, note) and
  say this is not a failure of the sweep: another run of this skill is
  writing to the same repository. If the maintainer knows that run is
  dead, they clear it with the `--force` command in the result's `hint`
  and re-run this step; never clear it on your own.
- Exit `2`: report the error and stop.

Release it after the recap, and **also on the stop-and-surface path** when
a post fails, so a failed run never leaves the lock held for its lease:

```bash
uvx --isolated --from ~/.cache/apache-magpie/vetted-ops/current/skill-lock skill-lock release issue-triage --repo <upstream> --token <token>
```

The lock is scoped to this skill and `<upstream>` only; other skills and
other repositories never contend. It lives under `run/locks/` in this
checkout's own personal layer in an adopted project (in the git directory,
shared by every worktree, otherwise), never in the working tree, so it
serialises runs from one checkout only. Runs from another worktree of an
adopted project, another clone or another machine are not serialised; the re-read before each write narrows that window but does
not close it. Details and exit codes:
[`tools/skill-lock/README.md`](../../../../tools/skill-lock/README.md).

<!-- END MAGPIE BLOCK: write-lock-detail -->

Post **one comment per confirmed proposal, sequentially**, even after parallel classification.
Before posting, check for bare maintainer names per
[AGENTS.md](../../../../AGENTS.md#mentioning-project-maintainers-and-security-team-members).
If replacing a name with its `@`-handle changes the approved text, show the revision and repeat Step 5.
Use the file-writing tool for the confirmed body so that shell expansions in issue text stay literal.

For **GitHub Issues**, read `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read policy` once before posting.
If its `upstream_repo`, `<upstream>` and `<issue-tracker-project>` do not all name the same repository, release the lock and stop.
Use the policy's absolute `workspace` as `<workspace>` and create a private directory for this run with `mktemp -d "<workspace>/issue-triage.XXXXXXXX"`.
For each issue, write the approved text unchanged to `<N>.md` in that directory.
Use its absolute path as `<body_file>` (quote it if needed) and the issue number without a leading `#` as `<N>`.
The dispatcher deletes the file on success.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller issue-triage repo-issue-comment <N> <body_file>
```

For other trackers, write the body to `/tmp/triage-<KEY>.md` and pass that file as `<tmp>` or its contents as a request payload.

- **JIRA**: REST POST to
  `<issue-tracker>/rest/api/2/issue/<KEY>/comment` with the body
  in the request payload, or `<jira-cli> issue comment <KEY> --body-file <tmp>`.
- **Other trackers**: project-specific; the recipe lives in
  [`<project-config>/issue-tracker-config.md`](../../../magpie-setup/templates/issue-tracker-config.md).

After each successful post, capture the returned comment URL for the Step 7 recap.
On a preparation failure, refusal, failed post or uncertain delivery, stop, report the affected item and release the lock.
Never retry automatically or fall back to a direct GitHub write.
Before the user reruns the remaining items with the `NN,MM,...` selector, reconcile uncertain posts against the issue comments.
