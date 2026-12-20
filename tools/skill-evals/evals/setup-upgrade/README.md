<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# setup-upgrade evals

Behavioral evals for the `setup-upgrade` skill.

## Suites (44 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-plan | ## Plan | 21 | mixed groups and bypass marking, hard lines to run-yourself, nothing to do, local-only script lines, linked worktree, non-Claude harness, isolated setup unknown vs absent, settings targets, stale shipped copy vs local edits, no history to compare, per-step install routing, shallow clone, personal layer not created yet, commit attribution (a differing value is a `[bypass]` Fix, `custom` goes to run-yourself, the built-in mod seated turns the hook off), a marketplace refresh installed from the plugin link with mode `0755`, a framework checkout with no plugin link handed to the user (never its own helper), the framework's grants for declared callers as one `vetted-op-grant add` Add item (an undeclared caller, or an unapproved policy, to run-yourself), and the rc, `uv.toml` and `agent-iso.sh` facts `host-probes` answers taken from it, not handed to the user |
| step-apply | ## Apply | 4 | drop applies the rest, changed-since-gathering skip, Check findings go to a second plan, one bypassed call per item |
| step-gather | ## Gather | 6 | which catalogues the gather summary calls for: isolated setup unchanged, fingerprint changed, update due, opted out, a checker copy too old to print the summary, and a gateway `SessionEnd` hook with no `timeout` |
| pointer-routing | # setup-upgrade | 13 | which sibling a situation sends the agent to: none on a routine run, `isolated-setup.md` when the isolated state is unknown, `script-copies.md` for a differing script copy, `gather-fallbacks.md` with no checker copy or no configuration, `move-the-version.md` when the version has to move, `settings-items.md` for a settings item, unreadable user settings or a keep-or-hide answer to record, `other-harnesses.md` on Codex or OpenCode, `hard-lines.md` for an unapproved vetted-ops policy or the committed reconciliation stamp |

## Run

```bash
# All cases
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/setup-upgrade/

# Single suite
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/setup-upgrade/step-plan/fixtures/
```

## Notes

- Every finding in a `report.md` states its slug, and `expected.json` uses those slugs, so the expected result is unambiguous.
- The harness sends only the named `SKILL.md` section plus `output-spec.md`.
  `## Plan` delegates classification to `plan-format.md` and `hard-lines.md`; the cases that depend on them also state the relevant facts in the findings.
- `step-plan` also includes `plan-format.md` (the approval grammar, *nothing to do* and the `[bypass]` item details live there; every plan reads it), `gather-fallbacks.md`, `isolated-setup.md`, `script-copies.md`, `settings-items.md` and `hard-lines.md`, and `step-apply` includes `script-copies.md` and `settings-items.md`: the conditional text those cases test moved there (the vetted-ops rendering detail now lives only in `hard-lines.md`).
  `pointer-routing` proves the pointers that lead to them.
  Its mutation check, run when the suite was added: with the seven pointer lines deleted from `SKILL.md`, cases 2–5 failed and case 1 still passed; for cases 6–10, with the `move-the-version.md`, `settings-items.md` and `other-harnesses.md` pointer lines deleted, all five failed.
  Cases 11–12 (2026-11-29) carry no pointer signal: with the two new `hard-lines.md` pointer lines deleted they still pass, because the Golden rules route every hard-line item to `hard-lines.md`; they stay as regression cases.
  `pointer-routing` also includes `record-and-summary.md`: the *Re-check and record* and *Summary* text moved there to keep the `SKILL.md` body under the harness load cap, and its pointers are still graded.
- `step-plan/case-5-linked-worktree` pins the main checkout's personal layer path.
- `step-plan/case-7-isolated-unknown` and `case-8-no-isolated` pin "not known" versus "confirmed absent" for the isolated-setup offer; they also pin the output shape (a `[bypass]` *Check* item and no offer, versus the offer with no items).
- `step-apply/case-1-drop` reflects that `drop 2,5` applies the rest immediately, with no second round.
- `step-gather` is a pointer-only step: no sibling file is pasted in, and the output spec names no file, so a case passes only when the `## Gather` text itself routes the read.
  Its mutation check, run when the suite was added: with the *Isolated setup* row and its attention rule deleted, cases 2, 3 and 5 failed; with the unconditional pre-change Gather, case 1 failed.
- `step-plan/case-15-commit-attribution` (2026-11-30) pins the attribution items; its mutation check: with the commit-attribution sections deleted from `settings-items.md`, the case failed (`run_yourself` empty).
- `step-plan/case-16-attribution-hook-off` (2026-11-30) carries no signal of its own: with the *built-in mod* paragraph deleted from `settings-items.md` it still passes, because the report's skipped-hook line is enough for the model to plan the item; it stays as a regression case.
- `step-plan/case-17-marketplace-term-bg` (2026-12-05) pins where a marketplace refresh of `claude-term-bg.sh` comes from:
  the plugin link `~/.claude/magpie/security-tools/agent-isolation/`, installed with mode `0755`, never `<framework>` under `~/.cache/apache-magpie/framework/`.
  Its three `has_*` keys read the `copy_commands` field through `assertions.json`.
- `step-plan/case-19-grants-one-step` (2026-12-16) pins the framework's grants for declared callers as one non-`[bypass]` *Add* item running `vetted-op-grant add`, while an undeclared caller stays under run-yourself; its mutation check: with the exception removed from `hard-lines.md` and from the `SKILL.md` golden rule, the case failed (`items` empty, both findings under `run_yourself`).
  Its policy is committed, so `has_commit_yourself_note` checks that the item line tells the user to commit the change; with that sentence removed from `hard-lines.md` → 1, the case failed on that assertion.
- `step-plan/case-20-grants-policy-unapproved` (2026-12-16) pins that an unapproved policy sends its missing grants to run-yourself too, after the approval; the report lists the approval finding first, since the plan keeps discovery order and the model otherwise flips between the two.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-19 | `c2f5a66c` (feat/vetted-op-read-host-probes) | `opus[1m]` | 2 | pass |  |
| 2026-12-18 | `e02432a7` (fix/setup-kiro-opencode-routing) | `opus` | 1 | `pointer-routing/case-3-script-copy-differs` failed 1 of 1; `pointer-routing/case-4-no-checker-copy` failed 1 of 1 | apache/magpie#3086 |
| 2026-12-16 | `0fb8af83` (feat/upgrade-vetted-op-grant) | `opus[1m]` | 1 | pass |  |
| 2026-12-07 | `c4daa33d` (fix/upgrade-routing-evals) | `opus[1m]` | 2 | `pointer-routing/case-1-routine` failed 1 of 2; `pointer-routing/case-2-isolated-unknown` failed 1 of 2; `pointer-routing/case-3-script-copy-differs` failed 1 of 2; `pointer-routing/case-4-no-checker-copy` failed 1 of 2; `pointer-routing/case-5-not-configured` failed 1 of 2 |  |
| 2026-12-06 | `69bed594` (fix/vetted-op-read-approved-policy) | `opus[1m]` | 1 | `pointer-routing/case-1-routine` failed 1 of 1; `pointer-routing/case-2-isolated-unknown` failed 1 of 1; `pointer-routing/case-3-script-copy-differs` failed 1 of 1; `pointer-routing/case-4-no-checker-copy` failed 1 of 1; `pointer-routing/case-5-not-configured` failed 1 of 1 |  |
| 2026-12-06 | `1a559c4e` (feat/setup-shipped-hash-manifest) | `opus[1m]` | 1 | pass |  |
| 2026-12-06 | `45b3f950` (feat/setup-verified-copy) | `opus[1m]` | 1 | pass |  |
| 2026-11-30 | `dbdfc2b8` (fix/drop-attribution-text-hook) | `opus[1m]` | 3 | pass |  |
| 2026-11-30 | `5e3105a7` (fix/gateway-sessionend-timeout) | `opus[1m]` | 2 | `pointer-routing/case-5-not-configured` errored 1 of 1; `pointer-routing/case-6-version-moves` errored 1 of 1; `pointer-routing/case-7-settings-item` errored 1 of 1; `pointer-routing/case-8-other-harness` errored 1 of 1; `pointer-routing/case-9-families-unreadable` errored 1 of 1 |  |
| 2026-11-29 | `9d208a41` (worktree-agent-a512ec9d46d9d810f) | `opus[1m]` | 2 | pass |  |
| 2026-11-29 | `4dd46e60` (opt/budget-sweep) | `opus[1m]` | 3 | `pointer-routing/case-7-settings-item` failed 1 of 3 |  |
| 2026-11-28 | `e07de43e` (ci/uv-everywhere) | `opus[1m]` | 1 | pass |  |
| 2026-11-28 | `703eee33` (opt/upgrade-split) | `opus[1m]` | 1 | pass |  |
| 2026-11-24 | `520d3a07` (fix/preflight-session-version) | `opus[1m]` | 2 | pass |  |
| 2026-11-15 | `1087814b` (perf/upgrade-gather-reads) | `opus[1m]` | 2 | pass |  |
| 2026-11-15 | `062c72ed` (perf/optimize-setup-upgrade) | `opus[1m]` | 1 | pass |  |
| 2026-11-09 | `51e73a33` (upgrade-skill) | `opus[1m]` | 1 | pass |  |
| 2026-11-05 | `7b6e5bbd` (fix/isolated-configured-user-settings) | `opus[1m]` | 1 | pass |  |
