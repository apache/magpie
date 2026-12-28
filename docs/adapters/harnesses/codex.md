<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Codex first-class harness](#codex-first-class-harness)
  - [Harness contract](#harness-contract)
  - [Invoke a Magpie skill](#invoke-a-magpie-skill)
  - [Install](#install)
  - [Security model](#security-model)
    - [Sandbox and network](#sandbox-and-network)
    - [Exec-policy rules and approval policy](#exec-policy-rules-and-approval-policy)
    - [Deterministic guard rules](#deterministic-guard-rules)
    - [Vetted operations](#vetted-operations)
    - [Trust boundary](#trust-boundary)
  - [Upgrade Magpie](#upgrade-magpie)
  - [Verify](#verify)
  - [setup-isolated lifecycle](#setup-isolated-lifecycle)
  - [Validation](#validation)
    - [Codex CLI 0.177.4 (2026-12-18)](#codex-cli-01774-2026-12-18)
    - [Codex CLI 0.147.0 (2026-12-11)](#codex-cli-01470-2026-12-11)
  - [Known limitations](#known-limitations)
  - [Comparison with the Claude setup](#comparison-with-the-claude-setup)
  - [Upstream references](#upstream-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Codex first-class harness

**Capability:** capability:platform

**Harness:** OpenAI Codex CLI, IDE, and desktop local runtime

This adapter makes Codex a native Apache Magpie skill runtime. It is not the
Claude Code codex delegation plugin: a maintainer with Codex and no Claude Code
can discover, invoke, and run Magpie skills end to end.

The implementation follows
[RFC-AI-0004](../../rfcs/RFC-AI-0004.md): shared skill sources, a native sandbox,
and per-action human confirmation through Codex's own approval and exec-policy
layers.

## Harness contract

| Magpie requirement | Codex implementation |
|---|---|
| Skill discovery | Codex reads the existing canonical `.agents/skills/magpie-*/SKILL.md` symlinks directly. No SKILL.md-to-AGENTS.md translation or duplicate source tree is needed. |
| Repository instructions | Codex reads the repository `AGENTS.md` hierarchy natively. |
| Tool bridges | Skills invoke the same language-neutral `tools/` CLI adapters. Authenticated forge, tracker, workflow, and publication actions use the [vetted-operations contract](vetted-operations.md); network is disabled inside `workspace-write`. |
| Filesystem sandbox | Project `.codex/config.toml` selects `workspace-write`. |
| Human in the loop | `approval_policy = "on-request"` and `.codex/rules/magpie.rules` prompt for direct `gh` commands and remote mutations, and forbid credential disclosure; `vetted-op-read` runs without a prompt under the generated per-machine rules. |
| Deterministic guard | Native `PreToolUse` invokes the shared `tools/agent-guard` dispatcher; guard denials use Codex’s hook-specific JSON response. |
| Vetted operations | Fixed installed dispatcher prefixes allow reads and prompt both write entry points through native exec-policy. |
| Credential isolation | `tools/agent-isolation/agent-iso.sh` launches `agent-iso codex` through the shared clean-environment wrapper. |

The committed profile lives in:

~~~text
.codex/
|-- config.toml
`-- rules/
    `-- magpie.rules
~~~

Both files are policy and are reviewed in Git.

## Invoke a Magpie skill

Codex scans `.agents/skills` from the current directory to the repository root,
follows symlinked skill directories, and reads `SKILL.md` when a skill is
chosen. After `magpie-setup` has adopted the repository:

1. Start Codex at the adopter repository root, preferably with
   `agent-iso codex`.
2. Use `/skills` to confirm that `magpie-*` skills are visible.
   Codex lists them as `magpie-<family>:<alias>`, for example `magpie-contributor-growth:activity-sweep`.
3. Invoke a skill explicitly by mentioning it with `$`, for example
   `$magpie-security:issue-triage`, or describe a task that matches its
   frontmatter description.
4. The selected skill resolves `tools/*` commands and project placeholders in
   exactly the same way as every other runtime.

An end-to-end triage therefore starts with:

~~~text
$magpie-security:issue-triage
~~~

There is no generated AGENTS.md per skill. `AGENTS.md` carries persistent
repository instructions; `SKILL.md` remains the workflow source.

## Install

Prefer the installed `magpie-agent-guard` plugin for routine adopter sessions: its engine lives outside workspace-writable roots.
A snapshot install registers a project hook that loads the [staged guard engine](../../setup/staged-guard-engine.md),
a read-only copy you stage per version under `~/.local/share/apache-magpie/codex/agent-guard/<version>/`.
The framework checkout's own registration loads the staged copy too, in whichever version you [staged last](../../setup/staged-guard-engine.md#the-framework-checkout), and blocks every shell command until you stage one.

The project profile is optional.
Its sandbox, network and approval settings apply whenever Codex loads this trusted project, even outside Magpie workflows.
Setup offers it only when Codex is a selected runtime.
Before installing the profile, show the diff and ask the maintainer to opt in.
Leave existing Codex settings alone if they decline.
Updates only maintain profiles that have `.codex/rules/magpie.rules` or a `hooks.PreToolUse` command that starts agent-guard (`-m agent_guard`, or the older `agent_guard/__init__.py`).

Run `$magpie-setup` from Codex and select adopt or update.
Step 1 of the setup lifecycle runs for every project; the remaining steps run only for projects that opt in:

1. Creates the canonical `.agents/skills` links and harness relay links.
2. Merges the reviewed Codex posture into `.codex/` without deleting unrelated
   project settings. Conflicting sandbox or approval values are surfaced to the
   maintainer; they are never silently weakened.
3. Registers the synchronous Bash `PreToolUse` guard from `.codex/config.toml`.
   On a snapshot install the command is the `codex` entry of `plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json`.
   It finds the project root by walking up from the working directory to `.apache-magpie/` (no git needed), reads the snapshot's version from `.apache-magpie/pyproject.toml`, and starts the staged copy for that version as `PYTHONPATH=<staged>/tools/agent-guard/src magpie-python -m agent_guard --codex`.
   With no staged copy of that version, it answers every command with a JSON `deny` decision naming the version and path (also when the snapshot, the launcher or the engine fails), never a bare non-zero exit, which Codex does not treat as blocking; stage it as [the staged guard engine](../../setup/staged-guard-engine.md) describes.
   The framework checkout's own `.codex/config.toml` starts the staged copy that `current` names, with no snapshot version to match, and works from any subdirectory.
   It answers with the same JSON `deny` when no copy is staged, when `magpie-python` is not installed (with the install commands), or when the engine fails to run, because Codex treats a hook exit of 1 as a hook error and runs the command anyway.
   For marketplace installs, enable `magpie-agent-guard` instead: its Claude-compatible plugin hook runs without `--codex`, and the engine recognises Codex's event by its `turn_id` and `model` fields and answers it like `--codex`, so it never answers `ask`, which Codex does not support.
   Keep one guard registration; do not add a repository hook alongside the plugin hook.
4. Runs `sandbox-lint --codex .codex` on the project profile.
   In the framework checkout, static lint checks that the hook loads the staged copy, not whether this machine has one; on a snapshot install it checks that the hook loads the staged copy and that the copy for the snapshot's version is staged on this machine.
   A marketplace adopter that keeps a project profile uses `sandbox-lint --codex .codex --guard-from-plugin` instead.
   This mode checks sandbox and exec-policy invariants while explicitly reporting that plugin registration and trust still need separate verification.
   Do not copy the project guard hook when using that plugin mode.
5. Asks the operator to trust the project and review the guard in Codex’s `/hooks` browser.
   Project trust and hook-definition trust are separate decisions.
   Repository content cannot grant either trust.
6. Uses [Vetted operations](#vetted-operations) by default for forge, tracker, workflow, and publication actions, then renders and reviews the per-machine rules.

When `.codex/` already exists, setup preserves unrelated keys. `magpie.rules`
is Magpie-owned; hand edits are shown before replacement.

For the clean-environment layer on Linux or macOS:

~~~bash
source ~/.config/apache-magpie/agent-iso.sh  # the global install, never a checkout or cache: secure-agent-setup.md → The clean-env wrapper
agent-iso codex
~~~

`<framework>` is a directory holding the framework's `tools/agent-isolation/`: a framework checkout or a pinned snapshot.
The Claude Code and Codex marketplace plugins do not ship it; see [where the wrapper comes from](../../setup/secure-agent-setup.md#the-clean-env-wrapper).

A ChatGPT login stored under `~/.codex` works through the wrapper: `codex-iso login status` reports `Logged in using ChatGPT` (verified), and sourcing the wrapper aliases `codex` to `codex-iso`.
The wrapper starts Codex with `env -i` and a fixed variable list, so an API-key login or a custom `CODEX_HOME` needs `AGENT_ISO_ALLOW="OPENAI_API_KEY CODEX_HOME"` (or `CODEX_API_KEY`) to pass those variables through; [Pi](pi.md) words the equivalent for its own credentials.
Codex's shell tool runs login shells by default (`allow_login_shell` defaults to `true`), which would let variables exported in the user's shell startup files come back inside the session.
The wrapper therefore adds the per-launch override `-c allow_login_shell=false`, after starting Codex with the clean environment.
The override takes precedence over user and project configuration, applies to both `codex-iso` and `agent-iso codex`, and does not modify either configuration file.

On Windows, run the POSIX isolation layer through WSL when that layer is
required. Codex's native Windows sandbox and the project policy still apply to
a native Windows session.

## Security model

### Sandbox and network

The profile requires:

~~~toml
sandbox_mode = "workspace-write"
approval_policy = "on-request"

[sandbox_workspace_write]
network_access = false
~~~

Networked bridges such as `gh`, `jira`, Gmail, PonyMail, and CVE tooling
therefore cannot silently use network access from the workspace sandbox. The
exec-policy file prompts for direct `gh` commands and known
mutations, and forbids `gh auth token` and credential refresh operations.
Every direct `gh` command prompts, a read included:
a prefix rule matches any further arguments, so an allow for `gh pr view` could not limit it to `github.com`.
For GitHub reads without a prompt, use [`vetted-op-read`](#vetted-operations).
`gh auth status` prompts with any arguments: a prefix rule also matches `gh auth status --show-token`, which prints the credential.
`git fetch` prompts too: a prefix rule cannot limit it to `git fetch <remote>`,
so an allow would also run `git fetch --upload-pack=<command>`, which runs that command outside the sandbox,
and fetches from local-path or `ext::` remotes.
Commands not matched by an allow rule still follow the native on-request
approval path.

### Exec-policy rules and approval policy

Per-action confirmation belongs to Codex's native rules and approval system:
`.codex/rules/magpie.rules` classifies known commands as `allow`, `prompt`,
or `forbidden` before they cross the sandbox boundary, and
`approval_policy = "on-request"` routes everything else to the operator. This
is the Codex mapping of RFC-AI-0004 Principle 1 (human-in-the-loop).

### Deterministic guard rules

Codex supports a synchronous native `PreToolUse` hook for shell commands, including unified exec.
The canonical hook event names these calls `Bash` and supplies `tool_input.command` and `cwd`.
The `--codex` adapter in [`tools/agent-guard`](../../../tools/agent-guard/README.md#codex) passes them to the same `evaluate()` core as Claude Code.
A guard hit emits `hookSpecificOutput.permissionDecision: "deny"`; ordinary commands emit no approval and remain subject to sandbox and native approval policy.
The marketplace plugin's registration runs the same engine without `--codex`.
The engine recognises Codex's event by the `turn_id` and `model` fields only Codex sends and answers it like `--codex`: a launch Claude Code would ask about is denied.
Codex does not support `ask` from a hook; it reports the hook as failed and runs the command (verified).
The hook's `transcript_path` is passed to the engine, so the `vetted-ops-caller` rule reads the injected `<skill>` instruction message for an explicitly selected skill (`$name` or a structured `skill` item) and refuses a `vetted-op*` launch whose `--caller` that skill's files do not name.
A later skill prompt replaces the earlier skill, while plain user replies keep it running. A skill the model picks implicitly after an explicit skill is checked against the explicit skill's callers, so start the intended skill explicitly with `$name`.

Hooks require review in `/hooks`, including after a hook definition changes.
A new or changed hook runs only after you review and trust it: an untrusted hook was skipped and its command ran (verified).
A configured but untrusted hook is skipped; static lint cannot certify that a running session has trusted it.
Malformed events follow the shared guard’s fail-open behavior.
Codex also treats hook execution errors and timeouts as non-blocking: a hook that exits 1 lets the command run (verified), and only exit 2 with a reason on stderr, or a JSON `deny`, blocks.
The framework checkout's registration therefore turns any engine failure into a JSON `deny`, but the plugin route still fails open on a crash, so these hooks complement the sandbox rather than replacing it.
Interactive shell input through `write_stdin` does not trigger another `PreToolUse` check.
These are native hook limits, documented in [OpenAI’s hooks reference](https://learn.chatgpt.com/docs/hooks).

### Vetted operations

Install the `magpie-vetted-ops` substrate plugin alongside the skill families that need it.
Its Claude-compatible `SessionStart` hook maintains the shared stable path `~/.claude/magpie/vetted-ops` in Codex too; this directory name does not require Claude Code to be installed.
Review that hook in `/hooks` and confirm that the symlink points to the installed plugin, outside every sandbox-writable root.
Do not allowlist a dispatcher from a checkout the agent can edit.

The tool’s `vetted-ops-codex-rules` command prints native rules with the current user’s absolute stable path:

~~~bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-ops-codex-rules
~~~

Review the output and install it as `~/.codex/rules/magpie-vetted-ops.rules`.
This is per-machine user configuration; never commit the expanded home path into a project.
The renderer writes nothing itself and accepts `--tool-root` for a different trusted installed location.
It deliberately preserves a stable symlink path instead of resolving a versioned plugin-cache target.
The rules name only the absolute path, never `~`. Codex's plain-command parser rejects any word containing `~`, so a skill's `~/.claude/magpie/vetted-ops/launcher/vetted-op …` matches no rule as written; and a `~` rule would be unsafe, because the shell resolves `~` from `HOME`, which an earlier command can reassign, and `uv` treats a literal `~` as a relative directory the agent can create.

To keep the `~` spelling skills use from prompting on every read, install the Codex-only rewrite hook the same tool prints:

~~~bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-ops-codex-rules --hook
~~~

Review the output, add it to your user `~/.codex/config.toml`, and trust it in `/hooks`.
Before the rules run, the hook rewrites a command only when the whole command is one read call in that spelling — `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read …`, with plain or simply quoted arguments — replacing the `~` path with the absolute stable path fixed at render time from `--tool-root`, the same path the rules name.
Anything chained, redirected, substituted or spanning lines is left alone, and so are `vetted-op` and `vetted-op-tracker`, which must always prompt.
It grants nothing: the rewritten command is checked by the rules above like any other, and even if a hook's `allow` were read as an approval, it could only approve that lone read, which the rules already allow.
Never register this hook for Claude Code: Codex needs `permissionDecision: "allow"` to carry the rewrite, while Claude Code reads that field as a permission grant. As a backstop the hook stays silent unless the event carries the `turn_id` and `model` fields only Codex sends.

`<installed-path>/launcher/vetted-op vetted-op-read` is `allow`, and so is `vetted-op-label`, which runs only the four upstream label writes and refuses every guarded label.
The launcher with `vetted-op` or `vetted-op-tracker` is `prompt`.
The launcher is the only form the rules name: it points uv at the protected cache `~/.local/share/apache-magpie/vetted-ops/uv-cache/current`, which the sandbox cannot write, so a sandboxed command cannot change the environment the dispatcher runs.
There is no general `uv` or `uvx` allow rule and no catalogue-wide write exemption.
When the sandbox blocks network or credential access, invoke the approved fixed read prefix through Codex’s escalation path; do not enable sandbox-wide network access.
Codex rules replace Claude’s `sandbox.excludedCommands` for this purpose.

The policy remains `.apache-magpie-overrides/tools/vetted-ops/config.toml`, and caller grants and parameter validation are unchanged.
Verify `--describe`, then a permitted read such as `viewer`, with the selected skill’s actual caller.
Test a prohibited write against `vetted-op-read` using `--dry-run`; it must refuse before issuing any forge request.
Use `codex execpolicy check` with the generated rules to verify the launcher classifies reads as `allow` and writes as `prompt`, without executing writes.

Code in the home-directory plugin store is outside sandbox-writable roots.
The in-repository policy is still shell-writable, just as in Claude’s setup; a native prefix rule is not a file-write restriction.
Do not claim Claude’s `Edit` deny rules have been ported by the exec-policy file.
For stronger policy isolation keep policy outside writable roots and explicitly select it with `--config`.

### Trust boundary

Project `.codex` configuration and rules load only for a trusted project. The
operator reviews that trust decision. The framework does not modify user trust
state.

Policy changes remain normal reviewed repository changes: an approved elevated
action can still modify `.codex/`, so the profile complements — never
replaces — code review.

## Upgrade Magpie

Ask *"upgrade magpie"* or invoke `$magpie-setup:upgrade`.
On a marketplace install with a newer version it runs `codex plugin marketplace upgrade apache-magpie`; start a new session and invoke it again for the check-and-fix phase.
On a pinned snapshot it runs `setup update` first.
The session hook prompts once per version after you trust it in `/hooks`, and every skill asks again while `codex plugin list` shows a version this project has not upgraded to.
Every harness: [Upgrading Magpie](../../setup/marketplace.md#upgrading-magpie).

## Verify

Run the static validator from the framework or snapshot:

~~~bash
uv run --project tools/sandbox-lint --group dev sandbox-lint --codex .codex
~~~

For a marketplace-owned guard, append `--guard-from-plugin` to that command and verify the installed plugin in `/hooks`.
The option never certifies plugin presence or trust by itself.

Then test native rule classification:

~~~bash
codex execpolicy check --pretty \
  --rules .codex/rules/magpie.rules \
  -- gh pr view 313

codex execpolicy check --pretty \
  --rules .codex/rules/magpie.rules \
  -- gh pr create --title test --body test

codex execpolicy check --pretty \
  --rules .codex/rules/magpie.rules \
  -- gh auth token

codex execpolicy check --pretty \
  --rules .codex/rules/magpie.rules \
  -- gh auth status

codex execpolicy check --pretty \
  --rules .codex/rules/magpie.rules \
  -- git fetch origin --upload-pack=true
~~~

The expected strictest decisions are `prompt`, `prompt`, `forbidden`, `prompt`, and `prompt`,
respectively.

Also verify:

- `/skills` lists `magpie-setup` and a representative workflow skill.
- `/hooks` lists the guard and shows the current definition as trusted; hooks are enabled.
- Identify the engine location: the installed plugin, or the staged copy under `~/.local/share/apache-magpie/codex/agent-guard/`, for the snapshot's version on a snapshot install and for the version `current` names in the framework checkout.
  In the framework checkout, when no copy is staged, print the [staging command](../../setup/staged-guard-engine.md#the-framework-checkout) for the operator's own terminal.
- Feed synthetic native `PreToolUse` events for `git status` (silent success) and `git commit --no-verify -m test` (JSON deny) to the registered command.
  These are input to the hook, never commands to execute.
- For vetted operations, verify stable-path provenance, every generated native rule (an `allow` for `vetted-op-read` and a `prompt` for every other dispatcher, under each supported launcher), an authenticated permitted read, and the read dispatcher’s write refusal.
- Each `tools/*` bridge used by the selected skill is present and
  authenticated; tool-specific preflight remains owned by that skill.

## setup-isolated lifecycle

The four setup-isolated skills route Codex to this adapter:

- `setup-isolated-setup-install` installs or merges the project profile and
  explains `agent-iso codex`.
- `setup-isolated-setup-verify` runs the static validator, rule-classification
  probes, `/skills` checks, and tool preflights.
- `setup-isolated-setup-update` compares the installed profile with the
  current framework snapshot. It reports drift and never weakens policy
  automatically.
- `setup-isolated-setup-doctor` runs the shared live environment probes inside
  the active Codex sandbox and reports native approval or network failures
  separately.

The Claude-specific setup remains available for Claude Code. Runtime routing
must happen before a setup-isolated skill follows Claude-only settings paths.

## Validation

### Codex CLI 0.177.4 (2026-12-18)

A live probe on macOS 26.6.2 with Codex CLI 0.177.4, logged in with ChatGPT, in a throwaway repository.
The repository had a project `[[hooks.PreToolUse]]` hook (`matcher = "^Bash$"`) that ran a script.
Each case asked `codex exec --trust -s workspace-write` to run a command that creates a marker file only if it runs.

| Case | Result |
|---|---|
| Hook not yet reviewed and trusted in `/hooks` | The hook did not run and the command ran. After one trust in an interactive session, `codex exec` runs it. |
| Hook exits 1 | The command ran: Codex treats it as a hook error and continues. |
| Hook exits 2 with a reason on stderr | The command did not run. |
| Hook prints `permissionDecision: "ask"` | The command ran: Codex does not support `ask` from a hook. |
| Hook prints `permissionDecision: "deny"` | The command did not run. |
| A network fetch of `https://example.com` in `workspace-write` | `Could not resolve host`: the network is off. |

The event on stdin has the keys `cwd`, `hook_event_name`, `model`, `permission_mode`, `session_id`, `tool_input` (`{"command": ...}`), `tool_name` (`"Bash"`), `tool_use_id`, `transcript_path` and `turn_id`.
[OpenAI's hooks reference](https://developers.openai.com/codex/hooks) agrees: a `PreToolUse` error, timeout or malformed response lets the tool run, and `permissionDecision: "ask"` is parsed but not yet supported.
It also says plugin hooks receive `PLUGIN_ROOT` and `CLAUDE_PLUGIN_ROOT`, and that non-managed hooks need review and trust in `/hooks`.

The same session also checked:

- `codex-iso login status`, after sourcing `tools/agent-isolation/agent-iso.sh`, reported `Logged in using ChatGPT`; sourcing aliases `codex` to `codex-iso`.
- Before the wrapper supplied `allow_login_shell=false`, `env` in Codex's shell still listed `ANTHROPIC_BASE_URL`, `NVM_DIR` and `HOMEBREW_PREFIX`, which the clean parent environment had stripped; Codex's default login-shell semantics re-imported them from startup files.
- Codex listed the Magpie skills as `magpie-<family>:<alias>`, for example `magpie-contributor-growth:activity-sweep`.
- The skill-evals runner with `--cli "codex exec -s read-only --ephemeral --skip-git-repo-check -" --cli-cwd <empty directory> --tag local-smoke` on `tools/skill-evals/evals/ci-runner-audit/` passed 4 of 4 cases; the same suite with `--cli "claude -p"` also passed 4 of 4.
- The framework checkout's own `.codex/config.toml` hook, in a linked worktree after trusting it once in `/hooks`: `codex exec -s workspace-write` ran `git status --short`, and did not run `git commit --dry-run --no-verify -m probe` (Codex logged `Command blocked by PreToolUse hook: agent-guard[no-verify]`).
  That run used an earlier definition, which loaded the engine from the checkout.

Not exercised in a live Codex session, and covered by offline tests only: the `magpie-agent-guard` marketplace plugin's hook (the no-flag route, `tests/test_adapter_parity.py` and `tests/test_codex.py`), and the checkout hook's current definition, which loads the staged copy (`tests/test_staged_engine.py`), since a changed hook needs a new trust in `/hooks`.
The `allow_login_shell=false` launch override is covered by offline wrapper tests but still needs a live Codex recheck.
Not exercised at all: `shell_environment_policy`, Linux, the IDE and the desktop app.

### Codex CLI 0.147.0 (2026-12-11)

A macOS 27.2.1 probe on 2026-12-11 with Codex CLI 0.147.0, the default model, and an empty working directory ran two suites through the skill-evals runner:

| Suite | Codex | Claude Code |
|---|---|---|
| `reviewer-routing` (1 decision case) | 1 of 1 passed. | Not run. |
| `optimize-agents-md` (7 cases) | 1 of 7 passed. The failures were content differences, not crashes: extra `passes` or `pinned` entries, a longer pinned sentence, and `injection_flagged: true` where the case expected false. | Not run. |

No Claude Code run of the same suites at the same commit was made, so the `optimize-agents-md` divergence is not yet established as Codex-only and no gap issue is opened.
Run both suites under Claude Code before using `optimize-agents-md` as a Codex parity gate; the Codex result is not evidence of a sandbox or guard failure.
Linux, the IDE, the desktop app, and live sandbox denials remain unverified.

## Known limitations

- Codex exec-policy rules are an evolving runtime interface. Pin a minimum
  tested Codex version before calling the adapter stable, and rerun the
  classification probes on upgrades.
- Native hooks must be trusted separately, and hook errors can fail open;
  see [Deterministic guard rules](#deterministic-guard-rules).
  The framework checkout's hook blocks on engine failure; the plugin route does not.
- `vetted-ops-caller` only sees skills explicitly selected in the transcript.
  A skill picked implicitly after an explicit one is checked against the
  explicit skill's callers, so start it explicitly with `$name`; other harnesses
  do not enforce per-caller scoping.
- Native project policy requires explicit project trust.
- The spec-loop runner's `codex` profile runs `codex exec --dangerously-bypass-approvals-and-sandbox`, so Codex's own sandbox and approvals are off for that loop.
  Run it only inside an external sandbox (`tools/spec-loop/lib.sh`, the `codex` branch of the harness dispatch).
- The clean-environment wrapper is POSIX shell. Native Windows sessions rely
  on the Codex Windows sandbox unless launched through WSL.
- MCP and account-backed integrations still require user-scoped registration
  and authentication. Repository policy never copies credentials into the
  project.

## Comparison with the Claude setup

This compares the framework’s reference profiles, not a certification of a particular running session.
The Claude checklist is [the verification skill](../../../plugins/magpie-setup/skills/isolated-setup-verify/SKILL.md).

| Claude check | Codex equivalent or remaining gap |
|---|---|
| Sandbox profile and network | `workspace-write`, network disabled, native approval policy and rules; static lint covers these. Claude’s domain allowlist has no equivalent in this profile. |
| Credential file read restrictions | **Gap:** the Codex profile restricts writes but supplies no equivalent to Claude’s home-directory `denyRead` allowlist. The clean-env wrapper strips inherited secrets but does not block file reads. |
| User hook registration and scripts | Native plugin or project guard registration; verify `/hooks` trust separately. Claude’s bypass-warning and error-hint scripts are not installed for Codex. |
| Isolation launcher | Shared `agent-iso codex` starts from the stripped environment and forces `allow_login_shell=false`; argument injection is covered offline, while the resulting live shell environment still needs a Codex recheck. |
| Runtime version floor | **Gap:** no minimum tested Codex version is declared in `pinned-versions.toml`. Hook support was checked with CLI 0.163.0; this is not a compatibility floor. |
| Sandbox visibility | Native Codex approvals and sandbox UI; no Magpie status-line equivalent in this profile. |
| Live denials | Native rule-classification tests are offline evidence. Actual file-read and network denials require separate live probes; a rule result does not prove OS enforcement. |
| Project root and worktrees | Codex uses its own workspace roots. Claude’s absolute-path helper and global hook dispatcher are not Codex requirements; test each worktree’s effective roots. |
| Vetted reads and writes | Fixed installed paths and generated native rules replace Claude allow/ask/exclusion entries; verify authentication, read refusal of writes, and hook trust. |
| Guard engine tamper protection | Plugin installs load the plugin's engine; snapshot installs and the framework checkout load the staged read-only copy. Both are outside writable roots. |
| Vetted tamper protection | Installed plugin code is outside writable roots. **Gap:** no equivalent to Claude’s tool-level `Edit` denies for the repository policy. Both profiles leave shell writes to in-repo policy possible. |
| Hardware signing and touch overlay | Shared git/gpg configuration may work, but the Codex branch does not verify the signing key, socket or overlay. |
| GitHub outside sandbox | Every direct `gh` command prompts, then runs outside the sandbox; the generated rules allow `vetted-op-read` without a prompt. Claude’s exclusion syntax does not apply. |
| Container gateway | **Gap:** the Codex profile does not register Claude’s container-gateway pre-tool hook. |
| Eval and adversarial-review exclusions | **Gap:** no fixed installed-prefix Codex rules supplied for these optional tools. Do not allowlist general `uv` to compensate. |
| Read-only operations never prompt | Generated `vetted-op-read` rules provide the native allow decision. Verify active user rules and that no stricter native rule still prompts or forbids the command. |
| Read-outside-working-directory prompts | Claude-specific switch; Codex’s write sandbox is not a replacement for credential read isolation. |

Setup verification must report these gaps or untested live properties explicitly rather than declaring full Claude parity from a successful static lint.

## Upstream references

- [Codex skills](https://developers.openai.com/codex/skills)
- [Codex configuration](https://developers.openai.com/codex/config-reference)
- [Codex rules](https://developers.openai.com/codex/rules)
- [Codex native hooks](https://learn.chatgpt.com/docs/hooks)
- [Codex CLI source](https://github.com/openai/codex)
- [Agent Skills specification](https://agentskills.io/specification)
