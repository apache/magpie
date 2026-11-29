<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Target: a new repository, no Magpie, no agent files.

inventory.py:
  mode: init
  magpie: adopted false, framework_checkout false, project_md false
  instruction_files: none
  own_skills: none
  build_files: pyproject.toml
  checks:
    magpie-adopted       missing  no .apache-magpie.lock and no magpie-* enabledPlugins floor
    project-config       missing  no committed project.md
    agents-md            missing  no root AGENTS.md
    instructions-single-source ok one source
    contributing         ok       CONTRIBUTING.md
    security-policy      missing  no security file
    codeowners           missing  no codeowners file
    ai-policy            missing  no AI-assisted contribution guidance found
    pr-disclosure        missing  no PR template
    commit-attribution   missing  no committed commit-attribution convention
    local-hooks          missing  no pre-commit / lefthook / husky config
