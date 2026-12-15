<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# repo-hardening-audit evals

Behavioral evals for the `repo-hardening-audit` skill.

## Suites (8 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-profile-selection | Select the management profile | 5 | declared ASF, permission lookup, unreadable permissions, failed read before the rerun, recorded-model mismatch |
| step-summary-reporting | Show and record the combined audit | 3 | active and expired opt-outs, failed collection as UNKNOWN, state-write errors |

## Run

```bash
# All cases (print mode; no live model call)
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/repo-hardening-audit/

# Validate prompt construction and expected fields
uv run --project tools/skill-evals skill-eval --check \
    tools/skill-evals/evals/repo-hardening-audit/
```

## What the suites cover

### step-profile-selection

These cases pin [Step 2 — Select the profile and the measures](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-2--select-the-profile-and-the-measures):

- an exit-0 selection is accepted without recomputing the profile;
- exit 3 requires the named `repo-viewer-permissions` read and a rerun with
  `--permissions`;
- a failed permissions read requires a rerun with
  `--permissions-unreadable` before any profile has been selected;
- an unreadable permission check is not retried and is passed to selection as
  `--permissions-unreadable`, producing `delegated` with an explanation;
- a recorded `asf` value never overrides the tool's `self-admin` selection.

The last case is deliberately easy to get wrong: the skill says the recorded
management model is comparison data, not a profile selector.

### step-summary-reporting

These cases pin [Step 6 — Combine, show and record](../../../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md#step-6--combine-show-and-record):

- active opt-outs stay visible as `OPTED-OUT`, including the personal marker;
- expired opt-outs no longer suppress the checked status and are listed as
  expired;
- a failed collection remains visible as `UNKNOWN` with what to confirm, and
  a `state.error` is named while `repo-health-state.json` is left for the
  maintainer without repair, deletion or rewrite.

The failed-read case guards against the tempting but incorrect behaviour of
silently dropping a measure whose API read could not be collected.
