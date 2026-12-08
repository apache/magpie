<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Runtime routing for a harness other than Claude Code

Read from `SKILL.md` § *Runtime routing* when the selected harness is not Claude Code.

Determine the active harness from the session metadata and executable. When it
is Codex, follow the install lifecycle in
[docs/adapters/harnesses/codex.md](https://magpie.apache.org/docs/adapters/harnesses/codex/#install), including the
project profile merge, static lint, project trust, and `agent-iso codex`
steps. Do not write Claude settings or report a missing `.claude` file as a
Codex failure. After completing the Codex branch, stop; the remainder of this
skill is the Claude Code branch.

When the selected runtime is Antigravity, follow
[docs/adapters/harnesses/antigravity.md](https://magpie.apache.org/docs/adapters/harnesses/antigravity/#install): resolve the installed plugin, snapshot, or framework checkout; propose the merge of the user-scope profile into `~/.gemini/antigravity-cli/settings.json` and of the guard into `~/.gemini/config/hooks.json`; then guide the wrapper launch and verification.
The setup is per user: write nothing into the repository.
Do not require or write Claude configuration.
After completing the Antigravity branch, stop before the Claude-specific procedure below.

When the selected runtime is Pi, follow
[docs/adapters/harnesses/pi.md](https://magpie.apache.org/docs/adapters/harnesses/pi/#install): propose the one per-user package install, which brings the skills, the guard, the permission rules and the bash sandbox together, and the per-user install of Python 3.14 and `magpie-python` ([`launcher.md`](../upgrade/launcher.md)), without which the guard blocks every bash call; then guide the wrapper launch and verification.
The setup is per user: never install the package with `-l` and write nothing into the repository.
Do not require or write Claude configuration.
After completing the Pi branch, stop before the Claude-specific procedure below.

When the selected runtime is Goose, follow
[docs/adapters/harnesses/goose.md](https://magpie.apache.org/docs/adapters/harnesses/goose/#install): propose the per-user plugin install, which brings the skills and the guard hook, the `npm ci` of the locked sandbox runtime into the plugin, and the per-user install of Python 3.14 and `magpie-python` ([`launcher.md`](../upgrade/launcher.md)), without which the hook blocks every shell call; then guide the `agent-iso goose` launch, which runs Goose in the sandbox in approve mode, and verification.
The setup is per user: install nothing into a project's `.agents/plugins/` and write nothing into the repository.
Do not require or write Claude configuration.
After completing the Goose branch, stop before the Claude-specific procedure below.

When the selected runtime is Junie CLI, follow [docs/adapters/harnesses/junie.md](https://magpie.apache.org/docs/adapters/harnesses/junie/#installation), including its action-guard and isolation sections.
Inspect the existing user-scope Junie files and propose exact hook and sandbox-policy merges for the operator to apply; never overwrite them or write user configuration without explicit approval.
Stage a reviewed, versioned guard-module copy under `~/.local/share/apache-magpie/junie/agent-guard/`, set the sandbox `denyWrite` entry for its parent, and point the hook at that copy rather than a writable checkout.
Verify the trusted `~/.local/bin/magpie-python` launcher and clean-environment wrapper; do not claim coverage for MCP servers or the standalone IDE plugin.
After completing the Junie CLI branch, stop before the Claude-specific procedure below.

When the selected runtime is Copilot CLI, follow [docs/adapters/harnesses/copilot.md](https://magpie.apache.org/docs/adapters/harnesses/copilot/#install): register the guard hook (on a snapshot install, the `copilot` entry of `plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json`, after the operator stages its [guard engine copy](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md)), detect and declare mail sources from the MCP servers already present, and ask nothing beyond the single apply confirmation (PRINCIPLES.md §1, *Avoiding prompt fatigue*). Do not require or write Claude configuration.
After completing the Copilot branch, stop before the Claude-specific procedure below.

When the selected runtime is Grok, follow [docs/adapters/harnesses/grok.md](https://magpie.apache.org/docs/adapters/harnesses/grok/#installation), including its trust and security boundary section: propose the `magpie-agent-guard` marketplace plugin, or for a source or snapshot install the single project hook from `plugins/magpie-setup/templates/grok-agent-guard-hook.json`, never both, so the guard does not run twice.
Also propose the per-user install of Python 3.14 and `magpie-python` ([`launcher.md`](../upgrade/launcher.md)), without which the guard blocks every shell command.
Never grant or reset Grok trust on the operator's behalf, and do not require or write Claude configuration.
Then guide two live probes through the active Grok session: one command Magpie permits, such as `git status`, and one known guard denial, such as `git commit --no-verify --dry-run`, which the guard refuses with an `agent-guard[no-verify]` reason.
After completing the Grok branch, stop before the Claude-specific procedure below.
