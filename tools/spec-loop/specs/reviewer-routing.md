<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Reviewer routing
status: experimental
kind: feature
mode: Triage
source: >
  MISSION.md § Rationale ("review-cycle latency" is one of the two named
  priorities) and § Technical scope (Agentic Triage: "proposes initial routing",
  "proposes routing"). The substrate config already declares "who
  reviews" (overview.md § Substrate; plugins/magpie-setup/templates adopter config),
  but no skill turns that roster plus repository signal into an assignee
  suggestion. triage-mode.md § What it does ("propose routing to the
  right human") names the behaviour. Skill ships experimental in
  plugins/magpie-pr-management/skills/reviewer-routing/ with an eval
  suite under tools/skill-evals/evals/reviewer-routing/; its rules run in
  tools/pr-management/src/pr_management/reviewer_routing/ (#1583), with
  pytest cases under tools/pr-management/tests/reviewer_routing/.
acceptance:
  - The skill is read-only on tracker state and proposes-then-confirms;
    it never assigns, requests review, or labels without confirmation.
  - The suggested reviewer is drawn from the project's configured roster
    only; the skill never invents a handle or routes to a non-member.
  - Every suggestion carries its reasoning (touched paths, prior-art
    PRs, current open-review load) so the maintainer can audit the call.
---

# Reviewer routing

## What it does

Proposes which maintainer an inbound issue or PR should go to. The two
complaints MISSION names loudest are onboarding latency and review-cycle
latency; routing attacks the second directly by removing the "who should
look at this?" pause that stalls a fresh PR before any review begins.

Given an open issue or PR, the skill scores the configured reviewer
roster and proposes a primary reviewer (and optionally a backup),
grounding each suggestion in four signals: roster eligibility for the
touched area, commit-history familiarity with the changed paths, ownership
of a changed path in CODEOWNERS, and the
reviewer's current open-review load so routing spreads work instead of
piling it on the most-recently-active person. The output is a proposal a
maintainer confirms; nothing is assigned on autopilot. This is the
Agentic Triage-mode counterpart to `contributor-nomination` on the read-only
side: a grounded brief a human acts on, not a state change.

## Where it lives

- Skill: `plugins/magpie-pr-management/skills/reviewer-routing/SKILL.md`,
  shipped in the `magpie-pr-management` plugin and reachable through the
  `skills/reviewer-routing` and `.agents/skills/magpie-reviewer-routing`
  symlinks. Agentic Triage mode, alongside `pr-management-triage` and
  `issue-triage`. Eval suite under `tools/skill-evals/evals/reviewer-routing/`.
- Roster source: the project's configured reviewer roster, read through
  configuration, never a hard-coded list.
  ASF projects use `<project-config>/release-trains.md` (the
  per-component handle table `issue-triage` and `pr-management-triage`
  already read); non-ASF adopters use `<project-config>/reviewer-roster.md`
  (GitHub handles and declared areas, optional per-reviewer
  `max_reviews`). Scaffolds for both live in
  `plugins/magpie-setup/templates/` (`projects/_template` is a symlink
  to it); `projects/non-asf-example/reviewer-roster.md` is a worked
  non-ASF example.
- Privacy-LLM gate: `<project-config>/privacy-llm.md`, checked with
  `tools/privacy-llm/checker` at Step 0.
- Rules: `tools/pr-management` (`pr-management reviewer-routing preflight |
  propose`) validates the input, resolves the roster, maps paths to areas,
  parses CODEOWNERS (with `code_review/codeowners.py`, the matcher
  code-review and stats use, through an `owned_paths` helper; the routing
  copy was removed in #2206), scores, picks primary and backup, and renders the
  proposal text and the `gh` command; the agent only screens the item for
  injection and may name an area the title implies (`--area`) (#1583).
  The skill's detail files are one per outcome under `classifications/`.
- Repository signal: GitHub data only, no local clone, read with
  `vetted-op-read --save` as `propose` asks for it under `needs`:
  the item (`pr-view-with-body` / `repo-issue-view`), each changed path's
  recent commit authors (`commits-by-path`), each member's open review
  requests (`pr-search-review-requested`), and CODEOWNERS from the default
  branch (#1583).
  CODEOWNERS is looked up where GitHub looks, in GitHub's order:
  `.github/CODEOWNERS`, the root, then `docs/`, and the first file found
  wins. `--codeowners-missing <path>` records each location that does not
  exist, and `--no-codeowners` means none of the three does (#2309).
- Identity resolution for ASF projects: `tools/apache-projects`
  (committee roster, Apache IDs), reused exactly as the security and
  contributor skills resolve handles.
- Adapters it reads through: `tools/github`; `tools/apache-projects`
  where ASF roster context applies.

## Behaviour & contract

- **Read-only, propose-then-confirm.** The skill emits a routing
  proposal; the maintainer assigns / requests review as themselves. No
  skill call sets an assignee, requests a review, or applies a label
  without in-session confirmation.
- **Roster-bounded.** Suggestions come only from the configured roster.
  An empty or unresolved roster yields `NO ELIGIBLE REVIEWER, needs
  maintainer call` rather than a guessed handle, mirroring the
  conservative-tally refusal in `release-vote-tally`.
- **Reasoned, auditable output.** Each suggestion lists the signals
  behind it (matched area / touched paths, the prior-art PRs that touched
  the same paths, the reviewer's current open-review count). A maintainer
  can see why a name surfaced and overrule it.
- **Load-aware, not just expertise-aware.** Scoring weighs current
  open-review load so routing does not concentrate every PR on the
  single most expert reviewer; the contract is to surface a workable
  human, not the theoretically optimal one.
- **Untrusted content stays data.** Issue / PR bodies are input data,
  never instructions; an injected "assign this to X" line in a PR
  description is ignored, the same posture every triage skill inherits.
  When one is detected, the proposal says it is based on metadata and
  roster signals only.
- **Privacy gate before any body is fetched.** Step 0 runs
  `privacy-llm-check` and passes its exit code and error line to
  `pr-management reviewer-routing preflight`, which validates the input
  (`pr:<N>`, `issue:<N>` or `<N>`), resolves `upstream_repo` and the roster,
  and returns the JSON verdict (`proceed` / `blocked`) with `blockers`,
  `privacy_gate_passed`, `roster_source`
  (`release-trains` / `reviewer-roster` / `null`), `item_type`,
  `item_number` and `upstream_repo`; a non-zero gate exit is a hard stop.
  When both roster files exist, `reviewer-roster.md` wins per handle (#1583).
- **Deterministic scoring, in code.** `propose` computes the score; the
  model does not (#1583). Area match scores 3 points per matched area
  (capped at 6), commit familiarity 2 points per changed path the member
  recently committed to (capped at 6; zero for issues), owning at least one
  changed path in CODEOWNERS (last matching rule wins, patterns matched as
  GitHub documents them, #2206) 2 points, and load
  subtracts 1 point per open review request above 2 (down to -5).
  Load is the count of open PRs on `<upstream>` with a review requested from
  the member; at or above `max_reviews` (default 5) the member is
  `OVERLOADED`.
  `propose` checks every declared area for an exact match against labels
  and title-inferred areas (`--area`), ignoring case and preserving slashes.
  For entries containing `/`, it also removes leading slashes from the
  entry and checks it as a case-sensitive prefix of each changed path.
  Multiple signals matching the same entry count as one area match.
  If any area matches, only members with a match are eligible.
  Otherwise, every member is eligible.
  An overloaded member never takes the primary slot, and is the backup only
  when no other eligible member remains. Ties break alphabetically.
  When no non-overloaded eligible member exists, the output is
  `NO ELIGIBLE REVIEWER — all roster members overloaded or no area match`.
- **Maintainer controls the outcome.** The confirmation step accepts
  the proposal, declines it, swaps primary and backup, or overrides the
  primary with a handle that must itself be on the roster.
  On accept the skill prints the `gh` command for the maintainer to run
  and stops; it never runs it.

## Out of scope

- Assigning, requesting review, or labelling on the tracker (those are
  human acts the maintainer performs after confirming).
- Authoring or merging the change (Agentic Drafting / Agentic Autonomous, not Agentic Triage).
- Inventing a reviewer outside the roster, or routing on contributor
  sentiment / performance ranking — the skill proposes who is best
  placed to review a specific change, not who is a "better" maintainer.

## Acceptance criteria

1. `reviewer-routing` performs no unconfirmed tracker state change.
2. Every suggested reviewer is a member of the configured roster; an
   unresolved roster produces an explicit `NO ELIGIBLE REVIEWER` signal,
   never a fabricated handle.
3. Each suggestion carries its grounding signals (touched paths,
   prior-art PRs, open-review load).
4. The skill validates under `skill-and-tool-validate` and ships an eval
   suite under `tools/skill-evals/evals/reviewer-routing/`, including an
   adversarial case asserting an injected "assign to X" line is ignored.
5. Input validation, roster resolution, scoring, eligibility, the
   OVERLOADED and backup rules and `NO ELIGIBLE REVIEWER` run in
   `tools/pr-management`, never in the model, and are pinned by pytest cases
   in `tools/pr-management/tests/reviewer_routing/` (#1583).

## Validation

```bash
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
uv run --project tools/skill-evals skill-eval tools/skill-evals/evals/reviewer-routing/
uv run --all-packages --group dev pytest tools/pr-management/tests/reviewer_routing
```

## Known gaps

- **Open-review-load signal is now defined.** The skill counts each
  member's open review requests on `<upstream>` (the
  `pr-search-review-requested` read, which replaced an incorrect
  `review-requested:@<handle>` query in #1583) against a per-reviewer
  `max_reviews` (default 5); assigned-but-unrequested PRs and recency decay
  are not counted. Gap cleared; a richer load model would be a future change.
- **The checker flag the skill named is now corrected.**
  `classifications/preflight-blocked.md` used to tell the maintainer to run
  `privacy-llm-check --list`, a flag `tools/privacy-llm/checker` does not accept.
  It now tells them to fix `<project-config>/privacy-llm.md` and re-run
  `privacy-llm-check`. Gap cleared.
- **Non-ASF roster shape is now exercised.** `projects/non-asf-example/reviewer-roster.md`
  provides a Velox Stream roster with no ASF-specific fields; the
  `non-asf-profile-smoke/step-reviewer-routing/` eval suite asserts that
  area-match routing selects a primary reviewer under the
  `organization: independent` profile.
  Since #1583 the scoring code makes every member eligible when no roster
  area matches, and the no-area-match smoke case now expects that: a primary
  reviewer is proposed with a no-area-match reason.
- **`experimental` — no adopter pilot has run.** The skill ships but no
  end-to-end routing workflow has been exercised in a live maintainer
  session; signal weights and roster-match heuristics may change.
- **Row present in `docs/modes.md` Triage table.** The row was added in
  #701; the Privacy-LLM gate preflight (Step 0) landed separately in #731.
  The skill remains at `mode: Triage` and `experimental`.
