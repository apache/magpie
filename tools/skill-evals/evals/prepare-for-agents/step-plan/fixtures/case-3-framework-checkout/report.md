<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Target: the Apache Magpie framework checkout.

inventory.py:
  mode: update
  magpie: adopted true, framework_checkout true, project_md true
  instruction_files: AGENTS.md (~8,800 tokens)
  own_skills: none
  checks:
    magpie-adopted       ok       floor/lock present
    project-config       ok       .apache-magpie-overrides/project.md
    agents-md            ok       AGENTS.md, ~8,800 tokens
    instructions-single-source ok one source
    contributing         ok       CONTRIBUTING.md
    security-policy      ok       SECURITY.md
    codeowners           missing  no codeowners file
    ai-policy            ok       CONTRIBUTING.md, AGENTS.md, docs/ai-contribution-policy.md
    pr-disclosure        ok       .github/pull_request_template.md has a disclosure
    commit-attribution   ok       commit-attribution.toml
    local-hooks          ok       .pre-commit-config.yaml
