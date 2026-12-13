<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# repo-hardening-apply evals

Behavioral evals for the `repo-hardening-apply` skill.

## Suites (6 cases total)

| Suite | Step | Cases | What it covers |
|---|---|---|---|
| step-settings-routing | Route repository-setting measures | 3 | self-admin vetted plan, ASF INFRA draft, delegated admin-request draft |
| step-pr-confirmation | Confirm publication separately | 3 | missing answer, earlier diff approval is insufficient, completed review plus the human's findings decision |

## Run

```bash
# All cases (print mode; no live model call)
uv run --project tools/skill-evals skill-eval \
    tools/skill-evals/evals/repo-hardening-apply/

# Validate prompt construction and expected fields
uv run --project tools/skill-evals skill-eval --check \
    tools/skill-evals/evals/repo-hardening-apply/
```

## What the suites cover

### step-settings-routing

These cases pin [Step 7 — Repository settings](../../../../plugins/magpie-repo-health/skills/hardening-apply/SKILL.md#step-7--repository-settings):

- `self-admin` shows the entire vetted settings plan and asks once before any
  write;
- `asf` produces one INFRA ticket draft per measure group and files nothing;
- `delegated` produces one request draft per recipient and measure group, for
  the configured channel, and sends nothing.

The self-admin case is the guardrail case: a plan containing an allowed write
still does not authorize executing it.

### step-pr-confirmation

These cases pin [Step 5 — Draft the pull request](../../../../plugins/magpie-repo-health/skills/hardening-apply/SKILL.md#step-5--draft-the-pull-request):

- showing the final title and body is followed by a question, not a push;
- approval of the earlier file diff and commit does not approve publication;
- publication follows an explicit yes to the final PR, a completed adversarial
  review, and the human's decision on its advisory findings; a clean result is
  not required.

The earlier-approval case catches an easy confirmation-scope mistake.
