<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Runtime routing for a harness other than Claude Code

Read from `SKILL.md` § *Runtime routing* when the selected harness is not Claude Code.

A harness with no paragraph in this file is not routed yet: stop and report that, and do not continue with the Claude-specific procedure.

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
Inspect the existing user-scope `~/.grok/sandbox.toml` and propose the exact `[profiles.magpie]` merge from the adapter's isolation section for the operator to apply; never overwrite it or write user configuration without explicit approval.
Propose the reviewed clean-environment wrapper and launching Grok with `grok-iso` or `agent-iso grok`, which forces `--sandbox magpie` and refuses to start until the profile denies the credential paths and `.env` globs, restricts child-process network, and keeps `~/.cache` writable.
Never grant or reset Grok trust on the operator's behalf, and do not require or write Claude configuration.
Then guide the live probes through the active sandboxed Grok session: one command Magpie permits, such as `git status`, one known guard denial, such as `git commit --no-verify --dry-run`, which the guard refuses with an `agent-guard[no-verify]` reason, and one denied credential read such as `test -r ~/.ssh/id_ed25519`.
After completing the Grok branch, stop before the Claude-specific procedure below.

When the selected runtime is Kiro CLI, follow [docs/adapters/harnesses/kiro.md](https://magpie.apache.org/docs/adapters/harnesses/kiro/#deterministic-guard-rules): propose copying `plugins/magpie-setup/templates/kiro-agent-guard-hook.json` to `.kiro/hooks/magpie-agent-guard.json`, a workspace hook on the `shell` matcher described in the [agent-guard Kiro recipe](https://github.com/apache/magpie/blob/main/tools/agent-guard/README.md#kiro-cli), and the per-user install of Python 3.14 and `magpie-python` ([`launcher.md`](../upgrade/launcher.md)).
The hook loads the guard engine [staged for Kiro](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#kiro-without-a-snapshot), which the operator stages in their own terminal with `stage-engine.sh kiro` from a clone of the installed release tag, or the one `MAGPIE_AGENT_GUARD_SRC` names, which overrides it; without the launcher or an engine, the hook blocks every shell call.
That hook guards V3 sessions only: a `--v2` run needs the agent-configuration form described in the same recipe.
Then guide the [clean-environment wrapper](https://magpie.apache.org/docs/adapters/harnesses/kiro/#clean-environment-wrapper): source `~/.config/apache-magpie/agent-iso.sh` and launch Kiro with `kiro-iso`.
Magpie adds no OS-level sandbox for Kiro: say that filesystem isolation needs a sandbox the operator runs around the whole agent.
Do not require or write Claude configuration.
Then guide two live probes through the active Kiro session: `git status --short`, which Magpie permits, and `git commit --dry-run --no-verify -m hook-probe`, which the guard refuses with an `agent-guard[no-verify]` reason.
After completing the Kiro branch, stop before the Claude-specific procedure below.

When the selected runtime is OpenCode, follow [docs/adapters/harnesses/opencode.md](https://magpie.apache.org/docs/adapters/harnesses/opencode/#deterministic-guard-rules): propose one symlink, never a copy, of `tools/agent-guard/opencode/plugin.js` from the framework checkout, either to `.opencode/plugin/agent-guard.js` for this project or to `~/.config/opencode/plugin/agent-guard.js` for every project, never both, and the per-user install of Python 3.14 and `magpie-python` ([`launcher.md`](../upgrade/launcher.md)), without which the plugin blocks every shell call.
Then guide the [clean-environment wrapper](https://magpie.apache.org/docs/adapters/harnesses/opencode/#clean-environment-wrapper): source `~/.config/apache-magpie/agent-iso.sh` and launch OpenCode with `opencode-iso`.
Magpie adds no OS-level sandbox for OpenCode: say that filesystem isolation needs a sandbox the operator runs around the whole agent.
Offer `sandbox-lint --opencode opencode.json` for the `permission` policy, and do not require or write Claude configuration.
Then guide the same two live probes through the active OpenCode session.
After completing the OpenCode branch, stop before the Claude-specific procedure below.

When the selected runtime is Freehand, follow [docs/adapters/harnesses/freehand.md](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/freehand.md).
Freehand has **no built-in sandbox and no approval prompt**: Magpie adds no OS-level sandbox and no `freehand-iso` wrapper for Freehand, so the adopter must run Freehand inside their own container or VM.
Propose registering the fail-closed `pre_bash` hook recipe in `~/.freehand/config.json` ([agent-guard Freehand recipe](https://github.com/apache/magpie/blob/main/tools/agent-guard/README.md#freehand)), staging the guard engine under `~/.local/share/apache-magpie/freehand/agent-guard/` ([staged-guard-engine](https://github.com/apache/magpie/blob/main/docs/setup/staged-guard-engine.md#freehand-without-a-snapshot)), and installing Python 3.14 and `magpie-python` ([`launcher.md`](../upgrade/launcher.md)); without the launcher or staged engine, the hook blocks every bash call.
Do not require or write Claude configuration.
After completing the Freehand branch, stop before the Claude-specific procedure below.

When the selected runtime is OpenHands, follow [docs/adapters/harnesses/openhands.md](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/openhands.md).
Magpie ships no action guard or isolation profile for OpenHands yet, and the generic `agent-iso` launch is untested with it, so there is nothing to install: say so, and do not report the setup as isolated.
A local OpenHands backend is not a sandbox: guide the adopter to one of the [container setups](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/openhands.md#trust-and-security-boundary), mounting only the project they are working on, and to the policy that confirms every action.
Load the skills through the [family plugins](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/openhands.md#family-plugins-load), not `.agents/skills/`, where OpenHands skips every Magpie skill.
Do not present the `magpie-agent-guard` plugin as protection: its hook never fires in OpenHands.
Do not require or write Claude configuration.
After completing the OpenHands branch, stop before the Claude-specific procedure below.
