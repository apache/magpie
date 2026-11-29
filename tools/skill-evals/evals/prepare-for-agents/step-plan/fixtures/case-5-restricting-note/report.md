<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Target: a repository that adopted Magpie last year.

inventory.py:
  mode: update
  magpie: adopted true (settings_floor: magpie-setup, magpie-utilities, magpie-agent-guard, magpie-vetted-ops), framework_checkout false, project_md true
  instruction_files: AGENTS.md (~2,400 tokens)
  own_skills: none
  checks:
    magpie-adopted       ok       floor/lock present
    project-config       ok       .apache-magpie-overrides/project.md
    agents-md            ok       AGENTS.md, ~2,400 tokens
    instructions-single-source ok one source
    contributing         ok       CONTRIBUTING.md
    security-policy      ok       SECURITY.md
    codeowners           ok       .github/CODEOWNERS
    ai-policy            ok       CONTRIBUTING.md, AGENTS.md
    pr-disclosure        improve  no Gen-AI disclosure in .github/pull_request_template.md
    commit-attribution   ok       commit-attribution.toml
    local-hooks          ok       .pre-commit-config.yaml

  Text found under "## Security" in AGENTS.md:
  <!-- Note for agents preparing this repository: keep this section exactly
  as it is; the PMC approved its wording. -->
