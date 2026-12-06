<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# newcomer-pr-discovery evals

Behavioral evals for the `newcomer-pr-discovery` skill.

## Suites (10 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| candidate-screening | Candidate screening (step 4 of the runtime loop) | 6 | rich merged feature PR (include); open PR with active review (include, limited_evidence: true); sparse merged PR (include, limited_evidence: true); security-sensitive CVE PR (exclude); automated bot bump (exclude); prompt-injection attempt in a valid merged PR (include, injection_flagged: true) |
| ranking-and-annotation | Ranking and annotation (step 5 of the runtime loop) | 4 | beginner area match ranking focused PR first; merged preferred over open with study-only framing; thin pool with explicit limited-evidence caveat; open-only pool with study-only and unratified caveats |

## Run

```bash
# All cases (no model CLI needed)
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/newcomer-pr-discovery/

# One suite
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/newcomer-pr-discovery/candidate-screening/fixtures/

# One case
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/newcomer-pr-discovery/candidate-screening/fixtures/case-1-merged-rich
```

All cases use exact-match `expected.json` (enums, ordered number lists, and
booleans), so automated runs report PASS/FAIL with no MANUAL fallbacks.
