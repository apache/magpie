<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Target: a repository that adopted Magpie last quarter.

inventory.py:
  mode: update
  magpie: adopted true (settings_floor: magpie-setup, magpie-utilities, magpie-agent-guard, magpie-vetted-ops), framework_checkout false, project_md true
  instruction_files: AGENTS.md (~3,100 tokens), CLAUDE.md (real file, same sha as AGENTS.md)
  own_skills: release-notes in .claude/skills and .agents/skills (diverged)
  checks:
    magpie-adopted       ok       floor/lock present
    project-config       ok       .apache-magpie-overrides/project.md
    agents-md            ok       AGENTS.md, ~3,100 tokens
    instructions-single-source improve CLAUDE.md is a copy of AGENTS.md
    own-skills-budget    ok       all under budget
    skills-single-source improve  release-notes: diverged copies in .agents/skills, .claude/skills
    own-skill-evals      ok       evals present
    contributing         ok       CONTRIBUTING.md
    security-policy      ok       SECURITY.md
    codeowners           ok       .github/CODEOWNERS
    ai-policy            ok       CONTRIBUTING.md, AGENTS.md
    pr-disclosure        ok       .github/pull_request_template.md has a disclosure
    commit-attribution   ok       commit-attribution.toml
    local-hooks          ok       .pre-commit-config.yaml
