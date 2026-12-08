<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Before its default behaviour, this skill applies any agent-readable overrides in
`{override_name}.md` in the personal layer
(`.apache-magpie-local/` when adopted, else the main checkout's in a linked worktree,
or `<git-common-dir>/apache-magpie/` when Magpie is only installed; first match wins) and
[`.apache-magpie-overrides/{override_name}.md`](https://magpie.apache.org/docs/setup/agentic-overrides/) (committed, project-wide)
in the adopter repo, if present.
See [Agentic overrides](https://magpie.apache.org/docs/setup/agentic-overrides/) for the contract.

**Hard rule**: agents NEVER modify the snapshot under `<adopter-repo>/.apache-magpie/`.
Local modifications go in the override file; framework changes go via PR to `apache/magpie`.
