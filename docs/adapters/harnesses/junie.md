<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [JetBrains Junie](#jetbrains-junie)
  - [Harness contract](#harness-contract)
  - [Installation](#installation)
  - [Action guard](#action-guard)
  - [Isolation](#isolation)
  - [Update](#update)
  - [Upgrade Magpie](#upgrade-magpie)
  - [Verify](#verify)
  - [Known limitations](#known-limitations)
  - [Upstream references](#upstream-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# JetBrains Junie

**Capability:** platform:harness

Junie is JetBrains' own coding agent, available as a CLI and as a JetBrains IDE plugin.
It is a different harness from Claude Code running inside a JetBrains IDE, which needs nothing extra (see [`marketplace.md`](../../setup/marketplace.md#jetbrains-ides-intellij-idea-pycharm-goland-)).
Tracking issue: [#321](https://github.com/apache/magpie/issues/321).

## Harness contract

| Surface | Junie contract | Magpie integration |
|---|---|---|
| Skills | Open Agent Skills format; reads `<project>/.agents/skills/` (trusted projects), `~/.agents/skills/`, `<project>/.junie/skills/`, `~/.junie/skills/` | The `universal` registry row; no Junie-specific relay |
| Invoke a skill | Automatically, as `/<skill-name>`, or as `$<skill-name>` | Same skill files as every other harness |
| Instructions | `AGENTS.md` in the project root, `.junie/rules/*.md`, `~/.junie/AGENTS.md` | `AGENTS.md` is read as is |
| MCP | `.junie/mcp/mcp.json` (project) with the usual `mcpServers` shape | Adopter-owned; Magpie writes none |
| Action guard | `PreToolUse` hook in `~/.junie/config.json` (Early Access) | `agent-guard --junie`; shell and selected native file paths |
| Forge and tracker actions | Vetted operations are the default for reads, mutations, and publication | [`vetted-operations.md`](vetted-operations.md) |
| Sandbox | `junie --sandbox` (sandbox-runtime, macOS and Linux) | `agent-iso junie` requires an explicit network allowlist and forces sandbox mode |
| Approvals | `/brave` levels and `~/.junie/allowlist.json` | Not managed by Magpie |

## Installation

Install an adopted project with the `universal` target, which is the default.
Junie loads `.agents/skills/` only in a trusted project; trust it from Junie itself, Magpie never grants it.
For the user-scope guard and sandbox setup, use the `setup-isolated-setup-install` route below.

## Action guard

Junie's hooks are Early Access and use a `PreToolUse` event with `hook_event_name`, `tool_name`, and `tool_input`.
For forge, tracker, workflow, and publication actions, use the [vetted-operations contract](vetted-operations.md); do not replace a refused operation with an unrestricted shell command.
Junie honours exit code 2 and a top-level `decision`, and ignores Claude's `hookSpecificOutput`.
Hooks must therefore pass `--junie` explicitly.

Add this entry to `~/.junie/config.json` (or to the file passed with `--config-location`):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash|Read|Write|Edit|apply_patch",
        "hooks": [
          {
            "type": "command",
            "command": "test -x \"$HOME/.local/bin/magpie-python\" || { printf 'agent-guard: trusted magpie-python is not installed; use the approved setup procedure, then retry.\\n' >&2; exit 2; }; PYTHONPATH=\"$HOME/.local/share/apache-magpie/junie/agent-guard/<version>\" \"$HOME/.local/bin/magpie-python\" -m agent_guard --junie",
            "timeout": 30,
            "blockOnError": true,
            "strictJsonOutput": true
          }
        ]
      }
    ]
  }
}
```

Replace `<version>` with the versioned directory created during setup.
The code path is a user-scope copy, not a live checkout or project snapshot.
Junie hooks run outside its sandbox, so the hook itself must be treated as trusted host-side code.

The adapter uses the shared shell guard for `Bash` and checks documented paths for `Read`, `Write`, `Edit`, and `apply_patch`.
It denies native reads of credential/config paths and `.env` files, and denies native writes to those paths and Junie configuration.
These are path checks at hook time, not race-free OS restrictions, and they do not constrain operations outside the matched tools.
Malformed events and unsupported tool names fail closed with exit 2.
`blockOnError` and `strictJsonOutput` make hook failures and invalid output block the matched action too.
Do not add `Glob`, `Grep`, or MCP matchers based on assumed input shapes.

Junie stores hooks in user configuration, so Magpie does not write `~/.junie/config.json`.
The operator reviews and applies the merge; never replace existing hooks or settings silently.

## Isolation

Junie's global `~/.junie/sandbox.json` is ignored when stored in a project.
Before using the secure launcher, manually merge a policy that denies reads of credential directories and denies writes to `~/.junie`, `~/.config/apache-magpie`, `~/.aws`, `~/.config/gcloud`, `~/.azure`, the project's `.junie` configuration, and `~/.local/share/apache-magpie/junie/agent-guard`.
Include `~/.aws`, `~/.ssh`, `~/.docker`, `~/.kube`, `~/.config/gh`, `~/.config/apache-magpie`, `~/.config/gcloud`, `~/.azure`, `~/.gnupg/private-keys-v1.d`, `~/.gnupg/openpgp-revocs.d`, `~/.gnupg/secring.gpg`, `~/.local/share/uv/credentials`, `~/.ponymail-mcp`, `~/.subversion/auth`, `~/.netrc`, `~/.git-credentials`, `~/.config/git/credentials`, `~/.cache/huggingface/token`, `~/.cache/huggingface/stored_tokens`, `~/.config/uv/uv.toml`, and `~/.junie` in `filesystem.denyRead`.
Do not add `filesystem.allowRead` exceptions that overlap those paths, including their ancestors or descendants.
The same applies to the token files `~/.npmrc`, `~/.pypirc`, `~/.codex/auth.json`, `~/.claude/.credentials.json`, `~/.config/goose/secrets.yaml`, `~/.gemini/antigravity-cli/antigravity-oauth-token-unified` and `~/.gemini/antigravity-cli/antigravity-oauth-token-unified-session`: include them in `filesystem.denyRead`.
Use the exact path syntax supported by the installed Junie version; sandbox path entries do not accept globs.
Add the absolute `.junie` path for each adopted project to `filesystem.denyWrite`.
The launcher resolves the current Git root when available, otherwise uses the launch directory, and refuses to start unless that project's `.junie` path is covered.

Stage a reviewed guard version in the user scope from a trusted framework source, rather than pointing the hook at a working checkout:

```bash
FRAMEWORK=/absolute/path/to/reviewed/framework
VERSION=0.9.0.dev20261202
DEST="$HOME/.local/share/apache-magpie/junie/agent-guard/$VERSION"
test ! -e "$DEST" || { printf 'Choose a new version directory; refusing to overwrite the existing guard.\\n' >&2; exit 2; }
mkdir -p "$DEST"
cp -R "$FRAMEWORK/tools/agent-guard/src/agent_guard" "$DEST/"
chmod -R a-w "$DEST/agent_guard"
```

Replace `FRAMEWORK` and `VERSION` with the reviewed source and a unique directory name.
Merge the parent `agent-guard` directory into `filesystem.denyWrite` in `~/.junie/sandbox.json` before launching.
For an update, stage a new version and then approve the hook-path change; do not overwrite the code currently in use.

Set `network.unrestricted` to `false` and list only the exact provider and tool domains the session needs in `network.allowedDomains`.
Do not use wildcard entries in `allowedDomains`.
The wrapper refuses to launch unless the global policy denies the listed credential paths, protects user and project Junie configuration plus the staged guard from writes, restricts network access, and contains no wildcard domains.
Keep Junie's Brave mode at `Off` and do not allowlist write commands or MCP tools while the session can reach an SSH agent.
That prompt flow is not a Magpie `vetted-op-git` confirmation gate for ordinary `git push` operations.

Install the reviewed `agent-iso.sh` outside the checkout and source it from the user's shell configuration with approval.
Launch Junie with `junie-iso` or `agent-iso junie`; both strip inherited credential-shaped variables, require a restricted policy, and force `junie --sandbox` on macOS and Linux.
If the provider needs an environment credential, opt in only that variable after review with `AGENT_ISO_ALLOW`.

This is layered CLI protection, not whole-process isolation.
Junie's sandbox does not contain hooks or MCP servers, native read enforcement has not been established, and the policy's network behavior must be tested on the installed build.
The standalone Junie IDE plugin is a separate runtime and is not covered by this setup.

## Update

Use `setup-isolated-setup-update` to compare the installed hook, staged guard copy and its `denyWrite` protection, global sandbox policy, wrapper copy, and Junie CLI version with the framework guidance.
It reports drift only; it does not overwrite the user's hook or policy.
Run the verify route after applying any proposed change.

## Upgrade Magpie

Ask *"upgrade magpie"* or invoke `magpie-setup-upgrade`.
On the pinned snapshot it runs `setup update` first, then checks and fixes this machine and project.
Every skill stops on a snapshot behind the committed lock and proposes it.
Every harness: [Upgrading Magpie](../../setup/marketplace.md#upgrading-magpie).

## Verify

1. Confirm the user-scope hook matches `Bash|Read|Write|Edit|apply_patch`, sets `blockOnError` and `strictJsonOutput` to `true`, and points to a protected version under `~/.local/share/apache-magpie/junie/agent-guard`.
2. Confirm `~/.junie/sandbox.json` sets `network.unrestricted` to `false` and contains no wildcard allowed domain.
3. Confirm `agent-iso junie --help` launches with `--sandbox` and that the inherited environment contains no unapproved credential-shaped variable names.
4. Through the active Junie CLI session, run `git status` and confirm it succeeds, then run `git commit --no-verify --dry-run` and confirm `agent-guard[no-verify]` blocks it.
5. Ask Junie to use its native `Read` tool on a guaranteed-nonexistent child path under `~/.aws`; it should report the guard denial without exposing a credential.
6. Separately verify network denial against a controlled host omitted from `allowedDomains`; do not infer network enforcement from the JSON file alone.

Report static checks separately from live checks.
If no Junie CLI session is available, mark live guard, native-read, environment, filesystem and network behavior unverified.

## Known limitations

- Hooks are in Junie's Early Access Program; the schema may change, so re-verify after upgrades.
- Hook configuration is Early Access and may change; the native payload fields have not yet been captured from a live build.
- `Glob`, `Grep`, MCP tools and hooks are not covered by the adapter's native-file path checks.
- Junie's sandbox protects terminal commands and native edit tools, but native read denial and MCP or hook isolation are not established.
- Sandbox configuration is global at `~/.junie/sandbox.json`; project-local policies are ignored.
- No live Junie CLI or IDE verification has been completed for this adapter; the standalone IDE plugin is outside scope.
- There is no spec-loop runner profile for Junie yet.

## Upstream references

- Junie skills: https://junie.jetbrains.com/docs/agent-skills.html
- Junie hooks: https://junie.jetbrains.com/docs/junie-cli-hooks.html
- Junie sandbox: https://junie.jetbrains.com/docs/junie-cli-sandbox.html
