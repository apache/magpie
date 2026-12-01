<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Phases `harness` and `docs`

Read this in Step 6.
Each item is a check with its evidence and the smallest fix; propose only the ones the evidence supports.

## Harness

What the agents themselves load and run in this repository.

- **Skill directories.** Project skills live once, in `.agents/skills/`, with relay symlinks from `.claude/skills/`, `.github/skills/` and the other harness directories, as [`setup`'s agent registry](../../../magpie-setup/skills/setup/agents.md) does for Magpie's own.
  A real copy in a second directory drifts; Step 5 handles it.
- **Links that leave the repository** (`links-inside-repo`).
  A broken link, or one pointing outside the checkout, works only on the machine that made it and was not inventoried; propose replacing it with a relative link inside the repository, or removing it.
- **Committed settings** (`.claude/settings.json` and the like).
  Allow the read-only and test commands contributors run all the time, so they are not prompted for each one.
  Flag any broad allow (`Bash(*)`, a whole interpreter, network tools) and any `defaultMode` that skips confirmation.
  Personal settings (`settings.local.json`) are gitignored, never committed.
- **MCP config** (`.mcp.json`, `.vscode/mcp.json`, `.cursor/mcp.json`).
  No tokens, keys or personal paths; credentials are read from the user's home directory or environment.
  Every server named is one the project actually uses and documents.
- **Local hooks** (`local-hooks`).
  Agents get the same gate as CI when the hooks run locally: propose a `pre-commit`-compatible config (or the project's existing hook manager) running the linters CI already runs, and an `AGENTS.md` line saying to install it.
  Never propose skipping a hook.
- **Attribution guard.**
  Where the project requires `Generated-by:`, the `magpie-agent-guard` plugin blocks an AI `Co-Authored-By:` before the commit exists; mention it with the floor in phase `families`.
- **CI that agent PRs trigger.**
  Fork PRs, many of them agent-authored, run the workflows: propose `workflow-security-audit` (`magpie-repo-health`) when `pull_request_target`, `workflow_run` or secrets in PR jobs appear.
- **Maintainer sandbox.**
  Maintainers running agents over private content should use the secure setup: `setup-isolated-setup-install`, a personal step, never committed for them.

## Contributor docs

What people read before they and their agents contribute.

- **`CONTRIBUTING`** (`contributing`).
  Add, or check, a short *"Working with an agent"* section: the disclosure rules below, that the contributor owns and can explain the change, which checks to run before asking for review, and the families useful to contributors from phase `families` with their install commands.
  It links `AGENTS.md` rather than restating it.
- **AI-contribution policy** (`ai-policy`).
  For an ASF project, restate the [ASF Generative Tooling Guidance](https://www.apache.org/legal/generative-tooling.html) for the project; [Magpie's own](../../../../docs/ai-contribution-policy.md) is a worked example.
  Elsewhere, ask the maintainer for the project's position before drafting one; never invent a policy.
- **PR template disclosure** (`pr-disclosure`).
  A checkbox or field stating whether and how generative AI was used.
- **Commit attribution** (`commit-attribution`).
  The project's trailer convention as `.apache-magpie-overrides/commit-attribution.toml` ([`docs/setup/commit-attribution.md`](../../../../docs/setup/commit-attribution.md)), so skills and the guard read one value.
- **`CODEOWNERS`** (`codeowners`).
  Lets `reviewer-routing` and the forge route agent PRs to someone who knows the area; propose it from the maintainer's own map, never guessed from commit history alone.
- **`SECURITY.md`** (`security-policy`).
  Says where to report privately, so neither a contributor nor their agent files a vulnerability as a public issue.
- **Issue templates.**
  Structured fields (version, steps to reproduce, expected result) make issues an agent can reproduce; `issue-reproducer` and `good-first-issue-author` use them.

## Deduplication and freshness, across all of them

- The same rule in `README`, `CONTRIBUTING` and `AGENTS.md`: keep it where its readers look first, link from the others.
- Commands named in any doc that the build files no longer have: show each with the file and line.
- Links and anchors: run the project's link checker over the whole tree; without one, check the links in the files this run changed.
