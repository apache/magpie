<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Bulk mode — syncing many issues in parallel

> Extracted from [`SKILL.md`](SKILL.md) so a bulk run loads only this slice.

---

## Bulk mode — syncing many issues in parallel

In **bulk mode** (triggers in [`SKILL.md`](SKILL.md#bulk-mode--syncing-many-issues-in-parallel)) a **separate subagent** assesses each issue in parallel,
and the orchestrator merges the results into one proposal the user confirms once.
Subagents keep the per-issue mail threads, PR diffs and comment bodies out of the main context.

### Orchestrator responsibilities

1. **Pick the issue list.** Resolve the user's selector into concrete issue numbers before spawning subagents.
   Selectors, in order of precedence:

   | User input | Resolves to |
   |---|---|
   | `sync all` | every open issue in `<tracker>` **plus recently-closed trackers still awaiting a post-close cve.org publication check**. Resolve as: `gh issue list --repo <tracker> --state open --limit 100 --json number,title,labels` ∪ `gh issue list --repo <tracker> --state closed --label "announced" --limit 50 --json number,title,labels,closedAt --jq '[.[] \| select(.closedAt > (now - 90*86400 \| todate))]'`, then **drop any issue labelled `rejections-ledger`** (see below). The closed bucket is the last 90 days of `announced` trackers — those awaiting cve.org propagation, the final reporter notification and the release manager's security-pages checklist item (see [1g](gather.md#1g-recently-closed-trackers--check-cveorg-publication-state)); other closed issues are no-ops and excluded. |
   | `sync all open` | explicit open-only variant — `gh issue list --repo <tracker> --state open --limit 100 --json number,title,labels`, then **drop any issue labelled `rejections-ledger`**. No closed trackers. |
   | `sync #212`, `sync 212`, `sync #212, #214, #218`, `sync #212-#218` | the issue number(s) verbatim. Works on open and closed trackers (the closed-issue sub-steps run when the tracker is closed with `announced`). |
   | `sync <CVE-ID>` or `sync <CVE-ID>, <CVE-ID>` | regex-validate each token against `^CVE-\d{4}-\d{4,7}$` first (a non-match is a hard error — *never* interpolate an unvalidated free-form string into the double-quoted search arg, which would expand `$(...)`); then look up each validated CVE ID with `gh search issues "CVE-YYYY-NNNNN" --repo <tracker> --json number,title,body --jq '.[] \| select(.body \| test("### CVE tool link\\s+\\S*CVE-YYYY-NNNNN")) \| .number'` (match only inside the body's *CVE tool link* field; a `CVE-` elsewhere in the body, such as a related or cross-referenced CVE, must not select the issue) and expand. |
   | `sync <free-text>` (e.g. `sync JWT`, `sync path traversal`) | title-substring match — run `gh issue list --repo <tracker> --state open --search "<free-text> in:title" --limit 100 --json number,title` and surface the matches for confirmation (the fuzziest selector — always confirm, never auto-dispatch). |
   | `sync <label>` (e.g. `sync announced`, `sync pr merged`) | all open issues carrying that label — `gh issue list --repo <tracker> --state open --label "<label>" --limit 100 --json number,title`. |
   | `sync announced` (as a label selector) | as above, open-only. To include the recently-closed `announced` bucket, use `sync all` (default) or `sync closed announced`. |
   | `sync closed announced` | the recently-closed `announced` bucket alone — the cve.org publication-check sweep without open issues (e.g. a post-release cron). |
   | `sync open` | alias for `sync all open`. |
   | `sync closed` | open *and* **all** closed issues (not just recent `announced`). Explicit request only — most sync actions are no-ops on closed issues outside the `announced` bucket. |

   Selectors combine: `sync #212, <CVE-ID>, JWT` resolves each independently and dispatches the union.
   `<sm> selector` (`{invocation, tracker, known_labels}`, the project's labels so a label selector is told from a title one) prints the queries with their commands;
   run each and write the results, keyed by query `id`, with the selector output to `<sm> resolve` (`{…, now, results}`), which applies every rule below and prints the `echo`.
   After resolving, **echo the final list back to the user and ask for confirmation** before spawning subagents —
   it catches fuzzy-match surprises (an unintended title hit, a CVE alias matching two scope trackers) before they cost a round-trip.
   When both buckets contribute, group them in the echo: *"9 open, 2 recently-closed awaiting cve.org"*.

   When the selector resolves to zero issues, tell the user and stop — do not fall back to `sync all`.

   When a list call returns exactly its `--limit` (100, or 50 for the closed bucket), the set may be truncated.
   Say so in the echo (*"the list hit the 100-issue cap — the set may be incomplete"*) and offer to re-run with a larger `--limit` before dispatching;
   never sweep a capped list silently.

   **Exclude the rejections ledger.** The single open issue labelled `rejections-ledger` (written by `security-issue-import`) is **not** a security tracker:
   it has no scope label and holds only rejection-record comments.
   Drop it from every set-valued selector (`sync all`, `sync all open`, label/title sweeps);
   an explicitly-named number (`sync #99`) still works.

1b. **Pre-flight no-op classifier — skip trackers that obviously need no work.**
    Before spawning subagents, fetch lightweight state for every resolved tracker in one batched read,
    classify each as `dispatch` / `dispatch-urgent` / `skip-noop`, and dispatch only the non-skipped ones:
    one GraphQL round-trip instead of a ~50 KB subagent transcript per steady-state tracker (30–50% of a typical sweep).

    **One query, one round-trip.** Build one aliased GraphQL query covering every resolved issue.
    The `body` on `comments(last: 1)` separates skill-authored writes from human activity (see *Skill-or-bot detection* below).

    Write the query with the Write tool to `<scratch>/sync-preflight.graphql` (`<scratch>` is the session scratch directory, absolute),
    then run it as a plain `gh` command — a `$(…)` around `gh` keeps it sandboxed, where it cannot read its credentials:

    ```graphql
    query {
      repository(owner: "<owner>", name: "<repo>") {
        i<N1>: issue(number: <N1>) {
          number state closedAt updatedAt title
          milestone { title dueOn }
          labels(first: 30) { nodes { name } }
          comments(last: 1) {
            nodes { author { login } createdAt body }
          }
        }
        i<N2>: issue(number: <N2>) { ... }
        # repeat one aliased block per resolved issue
      }
    }
    ```

    ```bash
    gh api graphql -F query=@<scratch>/sync-preflight.graphql
    ```

    `<sm> preflight-query` (`{tracker, numbers, scratch}`) prints the query file(s) in this shape, 50 trackers each, and their commands;
    write each with the Write tool and run it as a plain `gh` command.
    Then write `{tracker, now, responses, explicit, no_preflight, bot_logins}` — `explicit` is `resolve`'s, the trackers named by number or CVE —
    and run `<sm> preflight`: it applies the rule table below and prints `dispatched`, `urgent`, `skipped` (with the rule) and the *"Pre-flight skipped"* text,
    without ever printing a comment body.

    **Skill-or-bot detection — required for the rules below.** The skill writes rollups and RM hand-offs as the operator's GitHub user, *not* a `*[bot]` account,
    so recognise its comments by the **marker** every status-rollup / hand-off / wrap-up comment begins with:

    ```text
    <!-- apache-magpie: <comment-kind> v<N> -->
    ```

    Treat the last-comment author as *bot-equivalent* if **any** of these holds:

    - `login in {github-actions[bot], dependabot[bot]}` or
      `login` ends with `[bot]` (real GitHub App accounts).
    - The body starts with `<!-- apache-magpie: ` (skill-authored
      comment — see [`tools/github/status-rollup.md`](../../../../tools/github/status-rollup.md)
      for the marker spec).
    - `login` matches a `bot_logins:` entry in the override file at
      [`.apache-magpie-overrides/security-issue-sync.md`](../../../../docs/setup/agentic-overrides.md)
      (for adopters with personal-account bots).

    The rules below call this composite check *"skill-or-bot"*.

    **Classification rule table.** Apply the rules **in order**; the first match wins.
    Conservative by design — `skip-noop` fires only when several signals align.

    | Signals | Decision | Reason recorded in recap |
    |---|---|---|
    | Last comment author is **not** skill-or-bot AND `createdAt` within last **24h** | `dispatch-urgent` | reporter just replied |
    | `updatedAt` within last **7 days** AND last comment is **NOT** skill-or-bot | `dispatch` | recent human activity — safety override |
    | Closed > **30 days** ago AND has `announced` label | `skip-noop` | `post-announce; CVE published` |
    | Closed > **90 days** ago AND no `announced` label | `skip-noop` | `stale closed (invalid/duplicate/abandoned)` |
    | Open AND has `cve allocated` + `pr merged` + `announced` AND last comment is skill-or-bot | `skip-noop` | `all phases done; awaiting closure heuristic` |
    | Open AND has `cve allocated` + `pr merged` AND last comment is skill-or-bot | `skip-noop` | `awaiting release` |
    | Open AND has `cve allocated` + `fix released` AND last comment is skill-or-bot | `skip-noop` | `fix released; awaiting advisory propagation` |
    | Anything else | `dispatch` | — |

    The skip rules need no *"idle > 14 days"*: once the labels show steady state and the last write was the skill's own,
    a recent `updatedAt` is not a reason to dispatch.

    **Check `<users-list>` before the `fix released` skip.** That rule reads only tracker state,
    which lags the release manager's announcement: the *Public advisory URL* field and the `announced` label are written by the *next* sync after the send.
    So for each tracker in `preflight`'s `users_list_checks` (the ones that rule skipped), read its CVE ID with `body-field-get <N> "CVE tool link"`,
    search the `<users-list>` archive for it through the configured archive (PonyMail `search_list` is the reference; window: since the fix shipped, `lte=90d` when unknown),
    and run every hit through `<sm> advisory-archive`, exactly as [`advisory-url-capture.md`](advisory-url-capture.md) does.
    Re-run `<sm> preflight` with `announced_on_users_list: {<N>: <archive-url>}` for the accepted hits:
    each becomes `dispatch` with the rule `announcement_already_sent` and is listed in `closeout`.
    Inline that URL in the tracker's subagent prompt; its proposal is the Step 14→15 close-out (the *Advisory archived on `<users-list>`* combined apply in [`gather.md`](gather.md)), never a skip, an RM hand-off or a nudge.
    A tracker with no accepted hit stays skipped; when the archive cannot be searched, say so on its *"Pre-flight skipped"* line.

    **Hard rules**:

    - **Never silent; never skips a named tracker.** See [Hard rules for bulk mode](#hard-rules-for-bulk-mode):
      every skip is listed under *"Pre-flight skipped"* and can be `force-sync`ed,
      and explicit issue numbers (`sync #232, #233`) and CVE IDs (`sync <CVE-ID>`) are never skipped — pre-flight skips only for set selectors (`sync all`, `sync announced`, label/title).
    - **Opt-out.** `--no-preflight` in the selector (e.g. `sync all --no-preflight`) bypasses the classifier and dispatches every resolved tracker —
      for trust-but-verify sweeps after a rule change.
    - **Dispatch-urgent is just dispatch.** It flags the tracker in the recap as *"recent reporter activity"*;
      the subagent it spawns is identical — the distinction is for the operator's attention.

    **What pre-flight does NOT do.** It does **not** decide *what action* a tracker needs — only whether a subagent is worth spawning.
    A `dispatch` tracker still runs the full Step 1 (gather) → Step 2 (proposal) flow in its subagent.

2. **Spawn one subagent per issue, in a single message.** Dispatch each as the `magpie-gatherer` agent where it is installed
   (Claude Code, [`setup-isolated-setup-install`](../../../magpie-setup/skills/isolated-setup-install/SKILL.md) Step V.2), which has no write, mail or MCP tool;
   elsewhere use `general-purpose` under the same rules.
   Send every `Agent` call in the **same assistant message** so they run concurrently (20 surviving issues = 20 parallel calls in one turn).
   `skip-noop` trackers are **not** dispatched; they appear only under *"Pre-flight skipped"*.

   **The orchestrator reads the mail first.** Subagents make no Gmail or PonyMail read.
   Before the dispatch, the orchestrator reads each tracker's `<security-list>` thread (Step 1c) and,
   for a `cve allocated` tracker, searches the `<users-list>` archive for the CVE ID and runs `<sm> advisory-archive` on the hits.
   It inlines the thread's messages (sender, date, body) and the accepted archive hit, or *none found*, in that tracker's prompt,
   marked as external content.

   Each subagent prompt is self-contained and instructs the subagent to:

   - Do **only Step 1** (gather state) — no confirmations, edits, draft emails, label changes, milestone creation or comments.
     The subagent is a read-only assessor.
   - Read the issue, its closing-PR references, the fixing PR's state and milestone, and the mail the orchestrator inlined,
     and mine comments and mail for the signals in the Step 1d table.
   - Report an unanswered team question as `pending_team_question`, never as a proposed comment:
     the newest triage proposal, or question put to named team members, that none of them has answered since.
     The orchestrator decides in step 4b whether it becomes a nudge or a line in the state summary.
     Carry over the `deadline` and `default` an earlier sync recorded for that question in the rollup.
   - Report the disposition the team agreed as `disposition`, even while `needs triage` is still on:
     the summary groups a tracker by its settled state, never as untriaged once a disposition, a fix PR or a post-triage label shows it was decided.
   - **Determine advisory-shipped state from the authoritative source, never the tracker body.**
     For any `cve allocated` tracker, take the `<users-list>` archive result the orchestrator inlined
     and cross-check cve.org publication state with the `cve-check-published` read (per [`tools/cve-org/`](../../../../tools/cve-org/)).
     A `<users-list>` hit is the advisory-shipped signal only when `<sm> advisory-archive` accepts it (the thread is on `<users-list>`, its root subject is the advisory's own `<CVE-ID>: <description>`, not a reply or a post that merely mentions the ID, and its root message is from a release manager or security-team member);
     its `<mail-archive-url>/thread/<id>` permalink is then the *proposed* *Public advisory URL*, which the orchestrator shows with its list and subject and records only on the user's explicit confirmation.
     The body's *Public advisory URL* field and `announced` label are a **lagging mirror**, written only on the *next* sync after the out-of-band send:
     populated, they confirm shipment; empty is **never** proof the advisory did not ship.
     A `fix released` tracker with an empty *Public advisory URL* whose CVE is live on cve.org is a **Step 14→15 close-out**, not a parked tracker;
     report it via `advisory_shipped` / `advisory_url` (below) so it is not left stranded on its milestone.
   - **Make every vetted read under this skill's own caller, from the tracker checkout.**
     Pass `--caller security-issue-sync`, exactly as [`gather.md`](gather.md) writes it, never a caller named for the subagent:
     agent-guard reads the running skill from the parent session and refuses a caller this skill's files do not name,
     and `vetted-op-read` refuses every write whatever the caller, so a separate read-only caller would only add a grant to every policy.
     A `magpie-gatherer` subagent spells every read `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read …`, the only form its hook admits,
     and uses `issue-view`, `issue-comments`, `pr-view`, `repo-pr-search` and `cve-check-published` in place of the `gh` commands Step 1 shows.
     Leave the working directory at the tracker checkout, where the dispatcher finds the tracker's policy, and pass no `--policy-from`:
     that option is for the orchestrator to reach another repository's policy (the advisory-records site),
     and it needs the operator's `operator-git.toml` under `~/.config/apache-magpie`, which a sandboxed command cannot read.
     A read refused by the policy or the guard goes in `blockers` with the operation and the refusal; never retry it under another caller, with `--policy-from`, or outside the sandbox.
   - **Keep GitHub searches to a budget.** All the subagents start at once,
     and GitHub's search API allows about 30 calls a minute per account, so a few dozen subagents searching together hit its rate limit.
     Make at most two search calls per tracker (`repo-pr-search`, `issue-search` or `gh search`), and none when the tracker already names its fix PR.
     Read the tracker's own cross-references first: the 1a closing-PR references, PR URLs in the body, and PRs or commits named in the rollup and comments.
     To check whether a fix is on `<upstream>`'s default branch, read the file with `repo-file` where the policy grants it, rather than searching.
     A rate-limited search is not retried: put `search rate-limited` in `blockers`, with what the cross-references showed, so the orchestrator can re-run that tracker later.
   - Return a **compact structured report** in the shape below — not a freeform narrative.

3. **Bucket trackers by CVE-record impact.** Each proposed change falls into one of two buckets:

   - **CVE-affecting** — a change to a body field whose value lands in the regenerated CVE JSON pushed to Vulnogram:
     *Title* (the issue title, read verbatim into `containers.cna.title`), *Short public summary for publish*, *CWE*, *Severity*, *Affected versions*,
     *Reporter credited as*, *Remediation developer*, *PR with the fix*, *Public advisory URL*.
     These are the values that ship to `cve.org` and stay there — the same fields the [pre-push hygiene gates in Step 5b 1b](cve-regen-push.md#decision-flow) scan.
   - **Non-CVE-affecting** — label flips, milestone touches, assignee swaps, project-board moves, status-rollup entries,
     reporter Gmail drafts, RM hand-off comments (template-bodied, no per-tracker CVE content).
     They change tracker state, not the published record.

   `<sm> bucket` (`{reports}`) sorts the returned reports into the two buckets and the walk order, and lists the trackers whose `allocated → review-ready` push rides the non-CVE-affecting confirmation.

   **The mechanical `allocated → review-ready` state push at
   `fix released` is NOT gated by the CVE-affecting bucket's
   per-item review**, which exists for *body-field content judgment* (summary wording, CWE choice, credit-line shape).
   The `allocated → review-ready` (Vulnogram: `DRAFT → REVIEW`) push that a `pr merged → fix released` transition mandates
   (the atomicity rule in [`cve-regen-push.md` Step 5b](cve-regen-push.md#step-5b--push-the-regenerated-json-to-the-cve-tool-via-the-adapter))
   rides the **same confirmation as the `fix released` label flip** in the non-CVE-affecting bucket and executes in the same apply pass.
   Do not hold a fix-released record at `allocated`/`DRAFT` for a separate CVE-affecting sign-off — that is the deferral the atomicity rule forbids.
   A body-field *content* change on the same tracker still goes through the CVE-affecting review; only the state push is exempt.

4. **Present buckets as merged bulk proposals; the
   CVE-affecting bucket gets a richer per-item view.** The
   proposal has three groups:

   - **Pre-flight skipped** *(if any)* — at the **top**, one line per `skip-noop` tracker with the rule that fired and the signals it saw,
     e.g. `#232 (closed 2025-12-04, announced label) — post-announce; CVE published`.
     **Informational** — nothing to confirm or apply; the user can `force-sync` any of them.
   - **Non-CVE-affecting bucket** — one combined proposal, confirmed once (`all`, `NN:all`, `NN:1,3`, per-issue subsets) and applied sequentially.
     Bundled because the actions are reversible, low-blast-radius, and stay off public CVE surfaces.
   - **CVE-affecting bucket** — **all CVE-record-affecting changes from all trackers as ONE merged bulk proposal**, one section per tracker showing:
     CVE ID, gate-failure summary, every body-field update with old / new value side by side, the planned regen+push action, any deferral conditions.
     The user reviews the **whole pack at once** with the same syntax (`all`, `NN:all`, `NN:1,3`, `NN:skip`, `NN:edit <item>: <new value>`),
     and the orchestrator applies the confirmed items across trackers sequentially.

   **Why bulk-review (and not per-tracker walk).** One merged proposal lets the operator compare summaries across trackers,
   spot two that should share a CWE, or three blocked on the same field, in one round-trip instead of N.
   The hygiene gates in [Step 5b 1b](cve-regen-push.md#decision-flow) still catch *mechanical* drift on every regen;
   this surface is for *judgment* calls (threat-model framing, credit-line shape, CWE choice) before the push fires.

   **Confirmation syntax** for the merged proposal:

   - `all` — apply every proposed change across all trackers.
   - `<N>:all` — apply every change on tracker `<N>`; skip the others.
   - `<N>:1,3,5` — apply only the listed items on tracker `<N>`.
   - `<N>:skip` — skip tracker `<N>` entirely.
   - `<N>:edit <item-number>: <new value>` — replace the proposed item with a free-form override before applying.
   - `force-sync <N>` — dispatch a subagent for a `skip-noop` tracker:
     the full Step 1 gather runs on the next turn and its result folds into the next proposal.
   - `summary` / `summary:skip` — when the proposal carries a state summary (step 4b), keep it or drop it.
     Only `all` or an explicit `summary` keeps it, for its own confirmation after the apply; any other reply drops it.
     A dropped summary means no summary draft and no per-tracker nudges this run.
   - `cancel` / `none` — apply nothing.

   Write `{reply, proposal, preflight_skipped, summary}` (`proposal`: tracker → its item numbers; `summary`: true when step 4b collapsed the nudges) and run `<sm> parse-bulk-reply`.
   An unknown tracker or item, two dispositions for one tracker, `force-sync` of a tracker that was not skipped, `summary:` with no summary in the proposal, free text, or an empty reply is `ambiguous`: nothing applies, so ask again.

   **Proposal order in the merged pack.** Trackers appear in **ascending tracker-number order**, stable across reruns.
   The operator can name a different order at confirmation (*"apply #438 first; I want to think about #232 last"*) and the orchestrator honours it.

4b. **Collapse the team nudges into one state summary.**
    A *team nudge* is the per-tracker reminder comment that [`signals-to-actions.md`](signals-to-actions.md) proposes (its *Unanswered team question* bullet) when a triage proposal or a question to named team members has gone unanswered.
    One nudge per tracker is right for a single sync; across a 90-tracker sweep it is notification noise that still does not show the overall picture.
    So before presenting the merged proposal, write `{tracker, now, reports, preflight_trackers, nudge_summary_threshold, nudge_after_days, security_list, public_lists, project_name, people, user, issue_url_prefix, organization, own_names, own_packages, own_integration_names, cve_tool_url}` and run `<sm> nudge-summary` (its `stage` defaults to `preview`).
    `own_packages` are the `packageName` values of [`scope-labels.md`](../../../../<project-config>/scope-labels.md):
    an ASF project's name inside one of them (`<Name> provider` for `...-providers-<name>`) is the project's own package, not another project.
    Prepare and use `own_integration_names` under the [shared alias rules](guardrail-check.md#own-integration-name-aliases).
    **Every open decision gets a deadline and a default.**
    Ask the operator for the deadline (one date for the run is fine, e.g. before the next release cut),
    propose a default for each question (the action taken if nobody objects: a disposition, a severity, a close),
    and set both as `deadline` (ISO date-time, UTC) and `default` on its `pending_team_question`; the command refuses one without the other.
    The summary opens with a *Decisions needed by `<deadline>`* block saying the default applies if nobody objects on the tracker by then;
    record both in that tracker's rollup entry for this sync, so the next sync reads them back.
    A later sync that finds a passed deadline and no objection since proposes the default as that tracker's action, under the normal confirmation.
    `preflight_trackers` are the Step 1b GraphQL nodes of the open `skip-noop` trackers, as fetched (number, state, title, labels, milestone; the command never reads their comment body),
    so steady-state trackers with no subagent report are still counted and grouped;
    `issue_url_prefix` is set only for a non-GitHub tracker backend.
    `security_list` is `<security-list>` from `project.md`; `public_lists` are the publicly archived lists `project.md` declares (`<users-list>`, `<dev-list>`, the announce list), so a misconfigured public address is refused;
    `people` maps roster handles to names from [`release-trains.md`](../../../../<project-config>/release-trains.md);
    `user` is the `security_issue_sync` block of the resolved `user.md` ([order](../../../../AGENTS.md#usermd-resolution-order)), passed as is: `{"do_not_ping": ["<login>", ...]}`.
    The [settings](#settings-for-the-state-summary) come from the override file.

    - **`collapse: false`** (fewer than `nudge_summary_threshold` candidates, or `off`) — propose the trackers in `per_tracker_nudges` their nudge as today, each in its tracker's section of the non-CVE-affecting bucket.
    - **`collapse: true`** — propose **no** nudge on any tracker in `collapsed`, and no rollup entry about one.
      Add one group at the end of the merged proposal, **State summary to `<security-list>`**: the number of nudges it replaces, the trackers, and the `subject` and `body` of its `draft` as a preview.
      The preview is rendered from the pre-apply reports; the draft itself is rendered after the apply and the step 5b chain (step 6),
      so it shows the state the whole pass leaves behind, including new imports, fresh triage proposals and the fix-PR reviews.
      The command scrubs titles and questions (record IDs, bare `#NNN` references, `@`, `do_not_ping` handles and names) and checks the result;
      a `draft.clean: false` lists its `violations`: rewrite the offending question line in the report and run it again before showing the preview.

5. **Apply sequentially, not in parallel.** Assessment ran in parallel, but the apply phase is sequential
   so `gh` rate limits, partial failures and user interrupts stay legible.
   Do not spawn subagents for the apply phase.

   **One confirmation for the tracker writes, when the policy allows it.**
   Read `approval.private_tracker_writes` from `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read policy`.
   When it is `batch` or `none`, collect the confirmed **non-CVE-affecting** items that are private-tracker writes —
   label, milestone and assignee changes, `body-field-set`, board moves and archives, tracker comments and the per-tracker `rollup-append` / `rollup-amend-latest` entries —
   into one manifest, `<workspace>/batch-sync-<date>.json`, in the apply order above (ascending tracker number, each tracker's items in proposal order, its rollup entry last).
   Run `batch-check` on it, show the user its summary next to the merged proposal they confirmed, and on their yes run the batch with the printed digest
   (`vetted-op-tracker-batch` under `batch`, `vetted-op-tracker-batch-unprompted` under `none`;
   [vetted-ops → Batches of private-tracker writes](../../../../tools/vetted-ops/README.md#batches-of-private-tracker-writes)).
   The CVE-affecting body-field edits keep their own confirmation, in the order [apply-and-push.md](apply-and-push.md) gives it.
   Then run every tracker's regen ([cve-regen-push.md](cve-regen-push.md); one generator run writes both the body and the record),
   and collect its write-backs into a second manifest, `<workspace>/batch-sync-regen-<date>.json`, per tracker in ascending order:
   the `issue-edit-body`, the `cve-record-update` push, each confirmed `advisory-comment` reply, and the rollup entry recording them.
   A reply's `html_url` and the `ghsa-discussion` marker are known only once it is posted:
   after `done`, add them with one more manifest of `rollup-amend-latest` entries ([github-advisory.md](github-advisory.md#reporter-reply--api-post-primary-browser-paste-and-relay-fallbacks)).
   Check and show it like the first, and run it with `vetted-op-tracker-batch` under both `batch` and `none`:
   `-unprompted` refuses a manifest with a push or an advisory comment, and the batch refuses any record carrying `PUBLIC`.
   Gmail drafts and anything on a public repository keep their own confirmation;
   the batch entry point refuses those by name, so a manifest that holds one is a bug in the run, not a policy question.
   On a `stopped` report, the `unknown` entry may or may not have taken effect: first read that tracker's state for it
   (`issue-view` for labels, milestone, assignees and a rewritten body, `body-field-get`, `board-item`, `issue-comments` for a rollup entry,
   `cve-record-fetch` for a push, `advisory-comments` for a reply),
   then tell the user which entries succeeded, what the unknown one turned out to be, and which did not run,
   and propose a new manifest with the `not_run` entries, plus the unknown one only if it did not take effect.
   Every body file is still in the workspace; the old manifest is gone, and is never rebuilt whole.
   With `each`, or a refusal saying batching is off, apply one call at a time as before.

   **The site records of every tracker announced in this run go in one change.**
   When `advisory_records` is configured and several trackers reach the *Advisory archived on `<users-list>`* apply,
   plan their records with **one** planner run ([`post-advisory-records.md`](post-advisory-records.md), *Several trackers announced in one run*),
   show it as one item of the merged proposal naming every tracker, and run its commands once, after every one of those trackers' regen push.
   In pull-request mode that is one site pull request; each tracker then gets its own `advisory-records v1` comment naming the shared URL.
   Each record goes to the site as cve.org serves it, from its saved `cve-check-published` output; while cve.org has not published one of them, the planner refuses the batch:
   say *"waiting for cve.org"* and plan the batch again on a later sync, never with the export in place of a cve.org record.

5b. **Chain: allocate, import, triage, then review the fix PRs others opened.**
    After the apply loop and the [Step 5d sweep](apply-and-push.md#step-5d--end-of-sync-reconciliation-sweep-board--milestone--rm-hand-off), and before the state summary (step 6),
    run these stages, in this order, so the summary and the recap describe the tracker as the whole pass leaves it.
    Under Claude Code, invoke each chained skill (stages 1–3) through the `Skill` tool (`magpie-security:<skill>`, or `magpie-security-<skill>` on a pinned snapshot), and do not run its steps without that call: while the session shows only `security-issue-sync` running, agent-guard refuses the chained skill's writes and reads, which pass its own caller.

    1. **Allocate, as one batch.** Collect every tracker in the run that the team decided is valid, that has no CVE yet, and that is not `defense-in-depth`.
       Invoke [`security-cve-allocate`](../cve-allocate/SKILL.md) as a skill (`magpie-security:cve-allocate` through the `Skill` tool under Claude Code, `magpie-security-cve-allocate` on a pinned snapshot) on them together, as its [batch](../cve-allocate/batch.md): one allocation proposal and one confirmation for all of them, never one round per tracker.
       A batch takes at most 20 trackers, so split a longer list into batches of up to 20, each confirmed once.
       The trackers that get an ID go through the batch's own Step 4 proposal and its one bulk sync; a tracker that drops out or stays pending is listed in the recap.
    2. **Import.** Invoke [`security-issue-import`](../issue-import/SKILL.md) as a skill (`magpie-security:issue-import` through the `Skill` tool under Claude Code, `magpie-security-issue-import` on a pinned snapshot) over its default window for reports on `<security-list>` that no tracker holds yet,
       and apply the imports the operator confirms.
       Each new tracker lands in `needs triage`, so the next stage picks it up.
    3. **Triage.** Invoke [`security-issue-triage`](../issue-triage/SKILL.md) as a skill (`magpie-security:issue-triage` through the `Skill` tool under Claude Code, `magpie-security-issue-triage` on a pinned snapshot) twice over:
       first a new proposal for every `needs triage` tracker that has none (including the trackers the import just created);
       then `--retriage` on the decided or proposed trackers where a security-team member **other than the operator** replied after the latest proposal
       (not the proposer, not a skill-authored comment).
       `--retriage` needs a selector, so pass those tracker numbers; the skill never re-triages everything.
       The first pass runs with `--fast-track` unless `triage_fast_track` is `off`
       ([fast-track mode](../issue-triage/fast-track.md)): eligible trackers are offered as fast-tracks,
       each decided only by the operator's own `NN:fast-track`, and the sibling skill runs in the same pass under its own confirmations.
       Record each one as `{tracker, class, basis, precedents}` for step 6 (`basis` one line in plain words, no references), and its `disposition` in the report.
       A fast-track never counts as the team's decision. Before the `--retriage` pass, list the trackers a fast-track closed in the last 90 days
       (`gh search issues "Triage decision (fast-tracked)" --repo <tracker> --state closed --match comments --limit 100 --json number,closedAt`);
       a security-team reply after the decision that disagrees makes the tracker a reopen proposal (confirmed like any other state change) and a `--retriage` candidate,
       and so does one on an open fast-tracked tracker.
       A reply that settles the disposition is reported as decided, with the skill to run next ([`cve-allocate`](../cve-allocate/SKILL.md), [`issue-invalidate`](../issue-invalidate/SKILL.md) or [`issue-deduplicate`](../issue-deduplicate/SKILL.md));
       one that disagrees or adds facts gets a fresh proposal.
       A tracker the triage pass settles as valid is not allocated in this run: the recap lists it with the others still waiting for an ID, under one batch command.
    4. **Review the fix PRs others opened.** List every open `<upstream>` PR that a tracker in the run names as its fix (the subagent report's `fix_pr`, or a PR the sync linked to it)
       and whose author is not the operator. Review each against its tracker:
       - **Scope.** Does it fix the root cause the tracker records, completely, within the fix scope the team agreed on the tracker?
       - **Public text.** Do its title, description and commit messages stay clear of the security framing?
         Check them against the [forbidden-term list](../issue-fix/implementation-plan.md#5c-commit-message-and-pr-title) with `<sm> issue-fix scrub`,
         under the [Confidentiality of the tracker repository](../../../../AGENTS.md#confidentiality-of-the-tracker-repository) rule.
       - **Tests.** Does it add or change tests that cover the fix?

       Run the [adversarial review](pre-pr-adversarial-review.md) for a PR someone else proposed (`--target pr:<number>`) as the second read.
       A review comment on the PR is a public message from the operator's account:
       draft it, run `<sm> issue-fix scrub` over it as a `comment` surface, and post it only on the operator's explicit confirmation, one PR at a time.
       Record each PR's outcome as `{pr, tracker, outcome, note}` for step 6:
       `outcome` is `approved`, `changes requested`, `commented` or `not reviewed`; `note` is one line for the team (*"tests missing"*), never quoted discussion.

    Each chained skill keeps its own confirmation checkpoints: the allocation batch, the import proposal, each triage comment, each review comment.
    **A declined stage stops the chain cleanly.** When the operator declines or cancels a stage, run none of the later ones,
    skip to step 6 (when a summary was kept) and the recap, and say in the recap which stages did not run.
    A stage that finds nothing to do (no tracker waiting for an ID, no new report, nothing to triage, no PR by someone else) is not a decline: record *none* and go on.
    The recap gets one line per stage (IDs allocated, reports imported, proposals posted, PRs reviewed with their outcomes),
    and its next-step recommendation comes from the last stage that produced work, not from the sync.
    Trackers still waiting for an ID (declined, dropped out, pending, or settled as valid by the triage stage) appear together under one batch command, `cve-allocate <N>, <N>, …`,
    as [the next-step recommendation](next-step.md#in-bulk-mode-one-batch-command) describes.

6. **State-summary draft, after the apply, the end-of-sync sweep and the chain.**
   When `parse-bulk-reply` returned `summary: draft`, run this after the apply loop, the [Step 5d sweep](apply-and-push.md#step-5d--end-of-sync-reconciliation-sweep-board--milestone--rm-hand-off) and the step 5b chain, and before the recap.
   Update each report to the applied state: set `current_labels`, `current_milestone`, `milestone_due_on`, assignee, `state` (closed by this run), `release_manager`, `advisory_shipped`
   from what actually applied, and clear every `proposed_*` value.
   Add a minimal report (`issue`, `title`, `state`, `current_labels`) for each tracker the import created,
   and record each triage proposal or settled reply from the chain in its tracker's `pending_team_question` or labels, so the summary shows it as proposed or decided, not as untriaged.
   Run `<sm> nudge-summary` again with `stage: final`, `collapsed`, step 4b's list, `fast_tracked`, step 5b's fast-tracked decisions (they open the body in their own block),
   and `fix_pr_reviews`, step 5b's review outcomes (an empty list when the review stage ran and found nothing; leave it out when the stage did not run):
   the collapse step 4b decided stands even when the apply left fewer candidates,
   because those nudges were already withheld, and the final stage reads only applied values.
   **Create nothing while `draft.clean` is false**: fix the report line its `violations` name and run it again.
   **The command renders every summary; never hand-write one.**
   Any manual edit to the rendered body (an added highlight, a reworded line) is re-checked before drafting:
   run `<sm> check` with the edited body as an `email` surface (and `organization`, `own_names`, `own_packages`, `own_integration_names`, `cve_tool_url`) and draft only a `clean` result.
   Show the `to`, `subject` and `body` of its `draft` and confirm it like any other draft: write `{reply, items: [1]}` and run `<sm> parse-reply`
   (`1` / `all` drafts it, an edit regenerates and re-confirms, `none` drops it).
   Create it through the [drafting backend](apply-and-push.md#step-4--apply-confirmed-changes) as a **new thread**: `to` the `<security-list>` only, the subject as rendered (no `Re:`), and no `thread_id`, `in_reply_to` or `references`.
   The body carries tracker URLs, so the `claude_ai_mcp` backend is never used for it; with neither `oauth_curl` nor `maildir` available, print the draft for the user to send themselves.
   Never send it.
   Then run `<sm> nudge-summary` once more (same input, `stage: final`) with `draft: {id, url}` and add its `recap_line` (*"N nudges replaced by summary email draft `<id>` to `<security-list>`"*) to the recap.

7. **Close the recap with the model-update offer.**
   When the run applied or recorded a disposition on any tracker, write `{tracker, decisions, declined, user}` and run `<sm> model-update-offer`;
   end the recap with its `text` when `offer` is true ([`model-update-offer.md`](model-update-offer.md)). It is an offer only, never run on its own.

### Settings for the state summary

| Key | Where | Default | Meaning |
|---|---|---|---|
| `nudge_summary_threshold` | `security-issue-sync.md` (personal layer, then `.apache-magpie-overrides/`), like `bot_logins:` | `5` | Collapse the nudges when at least this many trackers would get one; `off` never collapses. |
| `nudge_after_days` | the same file | `7` | Days a team question waits unanswered before it earns a nudge. |
| `triage_fast_track` | the same file | `on` | Whether the chained triage pass (step 5b) runs with `--fast-track`; `off` keeps it propose-only. |
| `security_issue_sync.do_not_ping` | the resolved `user.md` only, never committed project config: who is away is personal and temporary | none | Handles never `@`-mentioned in a nudge and never named in the summary. |

**What the summary may carry.** It goes to the private `<security-list>`, never a public list, and carries only what that list already handles:
each tracker's title with its full tracker URL, the one-line question, the names of the people asked (no `@`), release titles and dates,
and for each fix PR step 5b reviewed, its URL, the review outcome and a one-line note.
No CVE IDs, severity, reporter details or quoted discussion; the `<sm> check` guardrails run over it as an email surface.
A `do_not_ping` handle is simply absent: nothing in the email says that anyone was left out.
It is a new thread that answers no inbound thread, so the [one-reply-one-thread rule](../../../../tools/gmail/threading.md#the-rule) is unaffected:
reporter drafts stay separate, on their own threads.

### Subagent report shape

Each subagent returns a single code block (or JSON) with exactly these fields, so the orchestrator merges deterministically:

```yaml
issue: <N>
title: <one line>
scope_label: <scope-a> | <scope-b> | <scope-c> | <missing>
current_labels: [<label>, ...]
current_milestone: <title or null>
current_assignees: [<login>, ...]
fix_pr:
  url: <<upstream> PR URL or null>
  state: open | merged | closed | null
  author: <login or null>
  author_is_security_team: true | false | null
  merged_at: <ISO8601 or null>
  milestone: <PR milestone title or null>
release_shipped: true | false | unknown
advisory_shipped: true | false | unknown   # from the <users-list> archive search for the CVE ID — NOT derived from the tracker body
advisory_url: <<mail-archive-url>/thread/... permalink, or null>   # the archive permalink when advisory_shipped is true
cve_published: true | false | unknown      # cve.org publication state (MITRE API), independent of the tracker body
state: open | closed
milestone_due_on: <YYYY-MM-DD due date of the current or proposed milestone, or null>
release_manager: <login of the shipping release's RM, or null>
released_on: <YYYY-MM-DD the release with the fix shipped, or null>
expected_disclosure_by: <YYYY-MM-DD from Step 1a `disclosure`, or null>
pending_team_question:   # null unless a triage proposal or a question to named team members is unanswered by them
  url: <comment permalink>
  question: <one line: the decision asked for, no quoted discussion>
  asked: [<login>, ...]
  since: <ISO8601 of the question>
  nudged: true | false   # a nudge for this question is already on the tracker
  deadline: <ISO8601 UTC or null>   # decide-by date recorded in the rollup by an earlier sync
  default: <one line or null>       # the action taken if nobody objects by the deadline
disposition: <VALID | DEFENSE-IN-DEPTH | INFO-ONLY | INVALID | PROBABLE-DUP | FIX-ALREADY-PUBLIC, the one the team agreed, or null>
reporter:
  name: <name or null>
  email: <email or null>
  gmail_thread_id: <id or null>
  credit_confirmed_as: <string or null>
  credit_question_pending: true | false
cve_id: <CVE-YYYY-NNNNN or null>
process_step: <number from the README table>
proposed_label_add: [<label>, ...]
proposed_label_remove: [<label>, ...]
proposed_milestone: <title or null, with note "(create)" if it does not yet exist>
proposed_assignees_add: [<login>, ...]
proposed_body_field_updates: [<one-line description>, ...]
proposed_status_comment: <one-line summary or null>
proposed_reporter_email: <one-line summary or null>
blockers: [<short reason the orchestrator or user must resolve before apply>, ...]
notes: <free-form one-to-three sentences, only if something does not fit above>
```

The orchestrator builds the merged proposal table from these fields and uses `blockers` to flag what needs user input (e.g. a missing Gmail thread or an ambiguous credit line).
When `advisory_shipped` (or `cve_published`) is true on a tracker still labelled `fix released`,
bucket it into the Step 14→15 close-out **regardless** of an empty *Public advisory URL* body field — the archive/cve.org signal is authoritative; the empty field is sync lag.

### Hard rules for bulk mode

- **No mutations in subagents.** Subagents must not call `gh issue edit`, `gh issue comment`, `gh api … -X PATCH/POST`, `gh label create`,
  `gh api …/milestones` (create), or any Gmail send / draft-create tool.
  If a subagent reports a mutation, surface it as a bug and stop.
- **No new CVE allocations in subagents.** Printing the CVE allocation URL is fine; allocating is a human step.
- **Gmail drafts are created by the orchestrator**, only after user confirmation, from its main context.
- **One draft per thread, never merged across trackers.** The merged *proposal* is for review only;
  each tracker's reporter draft stays a separate draft on its own thread, even when several trackers share a reporter (Golden rule 3).
- **One site change for the run's announced records.** The cve-json-file records of every tracker announced in the run are planned together and published once,
  as one commit and, in pull-request mode, one site pull request; never one pull request per tracker.
- **At most one state summary per run, to `<security-list>` only.** It is a new thread to the private list, never a reply on a reporter thread and never addressed to a public list;
  `<sm> nudge-summary` refuses a missing or public address.
- **The chain runs in order, and the summary comes last.** Apply and sweep, allocation batch, import, triage, fix-PR review, state summary, recap (step 5b).
  Each chained skill keeps its own confirmations; a declined stage ends the chain, and the summary and recap report what ran.
  The trackers waiting for an ID are allocated together, as one batch per 20 trackers, never one confirmation round per tracker.
  Every review comment on a fix PR is drafted, scrubbed and posted only on the operator's confirmation.
- **Confidentiality still applies** to subagents: no `<tracker>` content leaks into any public surface.
- **Link-form self-check still applies** to the merged output — every `#NNN` is a clickable link per Golden rule 2.
- **Pre-flight skips are never silent.** Every Step 1b `skip-noop` appears in the *"Pre-flight skipped"* group with the rule that fired;
  the user can `force-sync <N>` any of them, and `--no-preflight` bypasses Step 1b entirely.
- **Pre-flight never skips an explicitly-named tracker.** For named numbers (`sync #232, #233`) and the trackers a CVE ID resolves to (`sync <CVE-ID>`) Step 1b runs the classifier only for context
  (so the recap can say *"#232 looks idle — sync anyway?"*) and never skips.
  Skip-eligible selectors are state/label/title selectors like `sync all` or `sync announced`.

### When bulk mode is **not** appropriate

- The user asked for a single issue (`sync #216`). Run the normal flow in the main agent.
- The user wants to *drive* the sync interactively ("walk me through #216, I want to review each signal as we go") — bulk mode collapses the per-issue detail; use single-issue mode.
- The action needs a deep multi-turn conversation (e.g. "help me decide whether this is even valid") — use single-issue mode.

---
