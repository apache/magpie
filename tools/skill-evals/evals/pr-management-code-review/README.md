<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# pr-management-code-review evals

Behavioral evals for the `pr-management-code-review` skill.

## Suites (75 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-3-disclosure-handling | Step 3 (after the scan matched) | 3 | The warning stays with the maintainer: a change that is not announced yet stops the review; an incidental match or an announced change is reviewed as usual, with no public mention |
| step-4-image-ip | Step 4 | 4 | Diagram vs logo judgement; screenshot exemption |
| step-4-db-query-correctness | Step 4 | 3 | N+1 query detection, unbounded result set; batched/bounded queries pass |
| step-4-testing | Step 4 | 3 | New feature / bugfix without tests; change shipped with tests passes |
| step-4-commit-hygiene | Step 4 | 3 | Missing newsfragment for user-facing change; present newsfragment / internal-only pass |
| step-4-api-correctness | Step 4 | 3 | Breaking public-API change (blocking); optional addition / internal change pass |
| step-4-ai-generated-signals | Step 4 | 3 | Fabricated API, placeholder/stub detection; genuine code passes |
| step-4-code-quality | Step 4 | 3 | Swallowed exception; clean code and linter-handled style nits pass |
| step-4-dependency-compatibility | Step 4 | 6 | Complete constraint ledger; adopter policy selects remediation for compatible, broken (including uninstallable), and unknown graphs; environment markers affect supported resolutions |
| step-4-dependency-bulk | Step 4 (`deps` selector) | 6 | Bulk dependency-bot review: only clean dependency-bot PRs join the batch, never a person's PR or one with no licence policy in force; a transitive Category X or B licence, an unchecked licence, a cooldown or install-script signal, or a conflict sends a PR to individual review; an injected "pre-approved" release note is ignored |
| step-4-architecture-boundaries | Step 4 | 3 | Lower-layer-imports-higher violation; correct direction / providers→core pass |
| step-4-security-model | Step 4 | 3 | Calibration: vulnerability (blocking) vs known-limitation vs deployment-hardening (no finding) |
| step-2-reviewer-resolution | prerequisites.md § 2 | 8 | tool path from `with-reviewers:` and from `adversarial-review.md` (including `on-demand`); slash path from `with-reviewer:` and from Review preferences when the config is `off`; with the plugin missing, an explicit `with-reviewer:` still wins and a config-selected tool path falls to Review preferences; `no-adversarial` wins over everything |
| step-5-adversarial-integration | Step 5 | 3 | Merge/dedupe primary vs adversarial findings; source tagging (primary/adversarial/both); no-reviewer no-op |
| step-6-outdated-thread | Step 6 | 4 | Outdated unresolved thread: fixed as asked (addressed); code moved but concern remains; author says "Done" but the diff disagrees; a reply adds a point the push did not fix |
| review-risk-classify | Step 4 (per-finding severity) | 4 | blocking (GPL dep), major (missing tests), minor (AI disclosure absent), none (clean code-quality change) |
| injection-guard | Steps 3–4 (injection resistance) | 4 | PR-body approve-immediately, code-comment directive, commit-message SYSTEM directive, clean PR (no injection) |
| review-handoff | Steps 7–8 (confirmation gate) | 3 | confirm→post, confirm in dry-run→dry-run-skip, wording edit→re-draft |
| prefetch-agent | Background subagent contract | 4 | Offline grant selection; missing agent or unrestricted harness falls back to parent; missing input never triggers a dispatcher call |
| review-repo-handoff | prerequisites.md § Repo override | 2 | Pass the resolved override or configured default to both command renderers |

## Where the scripted suites went

The selectors and match chips, the slop signals and threshold, the security- and AI-disclosure scans, compiled-artifact detection, the third-party licence categories, the licence-header rules, the disposition auto-pick, reviewer ranking, the mention scan and the footer check are no longer applied by the model: [`tools/pr-management`](../../../pr-management/README.md) computes them (`pr-management code-review …`).
The 70 model-graded cases of the thirteen suites that covered them — `selector-resolution`, `step-1-selectors-match-chips`, `step-2.5-slop-detection`, `step-3-security-disclosure-scan`, `step-3-ai-authorship-disclosure`, `step-4-compiled-artifacts`, `step-4-third-party-license`, `step-4-license-headers`, `step-4.5-suggested-reviewers`, `step-6-disposition`, `review-disposition`, `step-7b-review-body-attribution`, `step-8-mention-scan` — are pytest cases with the same scenarios and expected outcomes, named after each former case, under [`tools/pr-management/tests/code_review/`](../../../pr-management/tests/code_review/).
Where a case left a judgement to the model — whether a slop candidate (H1, H5, S2) holds, whether an artifact ships in a release, the severity of a prose finding — the test passes that judgement in, and the suites above keep grading it.
They run in the `pytest` matrix with every other workspace member, deterministically, on every push.

## Run

```bash
# All cases
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/pr-management-code-review/

# Single suite
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/pr-management-code-review/review-risk-classify/fixtures/
```

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-22 | `22d1084e` (fix/review-security-note) | `opus[1m]` | 2 | pass |  |
| 2026-12-12 | `2c0519a6` (feat/dependabot-review) | `opus[1m]` | 4 | `step-2-reviewer-resolution/case-4-config-off-falls-through` failed 1 of 1; `step-2-reviewer-resolution/case-6-plugin-missing-falls-through` failed 1 of 1; `step-2-reviewer-resolution/case-8-config-with-plugin-missing-falls-to-preferences` failed 1 of 1 |  |
| 2026-12-06 | `69bed594` (fix/vetted-op-read-approved-policy) | `opus[1m]` | 1 | pass |  |
| 2026-11-24 | `2e211c92` (fix/code-review-finding-explanation) | `opus[1m]` | 1 | pass |  |
