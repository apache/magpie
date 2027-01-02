<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Secure agent setup](#secure-agent-setup)
  - [Quick start](#quick-start)
    - [Agent-guided (recommended)](#agent-guided-recommended)
    - [Manual Claude Code path (if you do not want the agent-guided path)](#manual-claude-code-path-if-you-do-not-want-the-agent-guided-path)
  - [Required tools](#required-tools)
    - [Install commands](#install-commands)
    - [Distro-specific shortcut — Linux Mint 22.x / Ubuntu 24.04 Noble](#distro-specific-shortcut--linux-mint-22x--ubuntu-2404-noble)
    - [Bumping a pinned version](#bumping-a-pinned-version)
    - [Raising the claude-code floor](#raising-the-claude-code-floor)
    - [Wiring the check script into a weekly routine](#wiring-the-check-script-into-a-weekly-routine)
  - [The framework's own `.claude/settings.json`](#the-frameworks-own-claudesettingsjson)
  - [Read-only vetted ops never prompt](#read-only-vetted-ops-never-prompt)
    - [The read-only gatherer agent](#the-read-only-gatherer-agent)
  - [Host-only uv state](#host-only-uv-state)
  - [Project-root coverage in the sandbox allowlists](#project-root-coverage-in-the-sandbox-allowlists)
    - [Why project-local, not user-scope and not committed-project](#why-project-local-not-user-scope-and-not-committed-project)
    - [Security rationale — why project-local is safe to write to](#security-rationale--why-project-local-is-safe-to-write-to)
    - [`sandbox-add-project-root.sh`](#sandbox-add-project-rootsh)
    - [When the helper runs](#when-the-helper-runs)
    - [Per-project vs whole-user scope](#per-project-vs-whole-user-scope)
  - [Working directories under the read-outside-working-directories block](#working-directories-under-the-read-outside-working-directories-block)
  - [The clean-env wrapper](#the-clean-env-wrapper)
    - [Automatic sandbox allow-paths](#automatic-sandbox-allow-paths)
  - [Sandbox-bypass visibility hook](#sandbox-bypass-visibility-hook)
    - [Why install it user-scope, not project-scope](#why-install-it-user-scope-not-project-scope)
    - [Install (user-scope)](#install-user-scope)
    - [Verify](#verify)
    - [Trade-offs](#trade-offs)
  - [Agent-guard deterministic guard hook](#agent-guard-deterministic-guard-hook)
    - [Extensible — any skill can contribute a guard](#extensible--any-skill-can-contribute-a-guard)
    - [Install](#install)
    - [Verify](#verify-1)
  - [Public-surface scrub (agent-guard guard)](#public-surface-scrub-agent-guard-guard)
    - [Term canonicalization](#term-canonicalization)
    - [Scoping and fail-closed gates](#scoping-and-fail-closed-gates)
    - [Trade-offs and runtime characteristics](#trade-offs-and-runtime-characteristics)
  - [Review findings curation mod (Claude Code plugin / hook)](#review-findings-curation-mod-claude-code-plugin--hook)
    - [Unsandboxed filesystem writes (`$.fs.write`)](#unsandboxed-filesystem-writes-fswrite)
  - [Duplicate candidate picker mod (Claude Code plugin / hook)](#duplicate-candidate-picker-mod-claude-code-plugin--hook)
  - [Multi-agent review comparison pane mod (Claude Code plugin / hook)](#multi-agent-review-comparison-pane-mod-claude-code-plugin--hook)
  - [Local security triage queue pane mod (Claude Code plugin / hook)](#local-security-triage-queue-pane-mod-claude-code-plugin--hook)
  - [Contributor activity sweep pane mod (Claude Code plugin / hook)](#contributor-activity-sweep-pane-mod-claude-code-plugin--hook)
  - [Sandbox-error hint hook](#sandbox-error-hint-hook)
    - [Why install it](#why-install-it)
    - [Why install it user-scope, not project-scope](#why-install-it-user-scope-not-project-scope-1)
    - [Install (user-scope)](#install-user-scope-1)
    - [Verify](#verify-2)
    - [Trade-offs](#trade-offs-1)
  - [Sandbox-state status line](#sandbox-state-status-line)
  - [Waiting-for-input terminal tint](#waiting-for-input-terminal-tint)
  - [Hardware security keys — signing and authentication](#hardware-security-keys--signing-and-authentication)
    - [Configure the key to require a touch](#configure-the-key-to-require-a-touch)
    - [Point git and ssh at the key](#point-git-and-ssh-at-the-key)
    - [Choose where the touch goes](#choose-where-the-touch-goes)
    - [Agent side: never blind-run a signing commit](#agent-side-never-blind-run-a-signing-commit)
  - [Hardware-key touch overlay](#hardware-key-touch-overlay)
    - [Install (user-scope)](#install-user-scope-2)
    - [Verify](#verify-3)
    - [From your own terminal — git's program config](#from-your-own-terminal--gits-program-config)
    - [Beyond git — ssh, scp, sftp and rsync you type yourself](#beyond-git--ssh-scp-sftp-and-rsync-you-type-yourself)
    - [Exact detection — scdaemon's request log](#exact-detection--scdaemons-request-log)
    - [Trade-offs](#trade-offs-2)
  - [Container gateway](#container-gateway)
    - [Why install it](#why-install-it-1)
    - [Install (user-scope)](#install-user-scope-3)
    - [Linux needs `allowAllUnixSockets`](#linux-needs-allowallunixsockets)
    - [Egress](#egress)
    - [Verify](#verify-4)
    - [Trade-offs](#trade-offs-3)
  - [Syncing user-scope config across machines](#syncing-user-scope-config-across-machines)
    - [What to track, what not to track](#what-to-track-what-not-to-track)
    - [Layout](#layout)
    - [Setting up a fresh host](#setting-up-a-fresh-host)
    - [Letting a sandboxed agent help with the sync](#letting-a-sandboxed-agent-help-with-the-sync)
    - [A minimal `sync.sh`](#a-minimal-syncsh)
    - [Extending `sync.sh`: share project memory across machines](#extending-syncsh-share-project-memory-across-machines)
    - [Extending `sync.sh`: expose tracked scripts on `$PATH`](#extending-syncsh-expose-tracked-scripts-on-path)
    - [Why a *private* repo](#why-a-private-repo)
  - [Adopter setup](#adopter-setup)
    - [Direct manual install](#direct-manual-install)
    - [Via a Claude Code prompt](#via-a-claude-code-prompt)
  - [Verification](#verification)
    - [Direct Bash verification](#direct-bash-verification)
    - [Via a Claude Code prompt](#via-a-claude-code-prompt-1)
  - [Keeping the setup updated](#keeping-the-setup-updated)
    - [Automatic reminders from the pre-flight](#automatic-reminders-from-the-pre-flight)
    - [Direct steps](#direct-steps)
    - [Via a Claude Code prompt](#via-a-claude-code-prompt-2)
  - [What a session looks like](#what-a-session-looks-like)
  - [See also](#see-also)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Secure agent setup

> [!NOTE]
> **Skill names here are the marketplace form.** A family-plugin install
> invokes these as `/magpie-setup:isolated-setup-install`. On a pinned-snapshot
> or self-adoption install, use the single token instead —
> `/magpie-setup-isolated-setup-install`. See
> [Skill names differ by install method](marketplace.md#skill-names-differ-by-install-method).

**Audience: adopters.** This document walks through every install
step for the secure agent setup — pinned tool versions, the
framework's Claude Code and Codex runtime policies, the clean-env
wrapper, the sandbox-bypass-warn hook, the sandbox-state status
line, hardware security keys for signing and authentication with
a touch policy and the full-screen touch overlay that goes with it,
multi-host syncing, the agent-guided install / verify /
keep-updated prompts, and the five session screenshots that show
what a working setup looks like in action. Read this end-to-end
and you will have the secure setup running.

**Why** this setup is shaped the way it is — the threat model it
addresses, how the three layers fit together, what bubblewrap /
Seatbelt actually do at the OS layer, where the residual blind
spots are — lives in the companion document
[`secure-agent-internals.md`](secure-agent-internals.md). It is
optional reading for adopters; required reading for anyone
modifying the setup or debugging an unexpected denial.
How the setup compares with other ways to isolate an agent, what it does not cover, and how to combine it with a sandbox around the whole agent is in [`agent-isolation-approaches.md`](agent-isolation-approaches.md).

The framework's tracker repo and `<security-list>` thread content are
**pre-disclosure CVE material**. A default agent session with
unfettered access to `~/`, all environment variables, and a
permissive network egress can — by accident or via a prompt-injection
attack hidden in an inbound report — exfiltrate cloud credentials,
SSH keys, GitHub tokens, the Gmail OAuth refresh token, and similar
host-level secrets. This setup does not eliminate that risk; it
reduces it to the project tree.

## Quick start

If you just want the secure setup running, follow this short
path. The rest of the document below expands every bullet here
with the *why* and the trade-offs; you can return to it whenever
you want the full picture. For the rationale and mechanism behind
each layer, see
[`secure-agent-internals.md`](secure-agent-internals.md).

Codex has a harness-native project policy and rules contract. Read the
[Codex first-class harness adapter](../adapters/harnesses/codex.md) for that
runtime's exact install, sandbox, HITL, verification, and Windows
mapping. The long-form sections below remain the canonical Claude Code
setup; the four `setup-isolated-*` skills route Codex to the adapter
before entering any Claude-only settings flow.

The same four skills route Antigravity to its [setup lifecycle](../adapters/harnesses/antigravity.md#setup-isolated-lifecycle), which configures the user's `~/.gemini/` files once and never asks for per-repository setup.
They route Pi to its [setup lifecycle](../adapters/harnesses/pi.md#setup-isolated-lifecycle): one per-user package install carries the action guard, the permission rules and an OS sandbox for bash, all derived from the same Claude Code baseline.
They route Goose to its [setup lifecycle](../adapters/harnesses/goose.md#setup-isolated-lifecycle): one per-user plugin install carries the guard hook and the baseline's deny rules, and `agent-iso goose` runs the whole Goose process in sandbox-runtime in approve mode.
They route the Junie CLI to its [setup lifecycle](../adapters/harnesses/junie.md): the hook checks shell commands and selected native file paths, while `junie-iso` requires a restricted global sandbox policy and forces `--sandbox`.
Junie's hooks and MCP servers remain outside that sandbox, so this is not whole-process isolation.
They route Kiro CLI to its [adapter page](../adapters/harnesses/kiro.md) and OpenCode to its [adapter page](../adapters/harnesses/opencode.md): a guard hook for Kiro and one symlinked guard plugin for OpenCode, each with a `*-iso` clean-environment wrapper and no Magpie OS-level sandbox.

### Agent-guided (recommended)

If you have Claude Code installed and a clone of `magpie`
on the host, the framework ships six skills that walk every
step interactively. Each surfaces sudo / shell-rc / settings-file
changes for explicit approval before applying — nothing
privilege-elevating runs without you saying so.

With Codex, start the repository through `agent-iso codex`, invoke the
same skills by their `$magpie-<family>:<alias>` names, and follow the Codex branch they
select. The end state and verification commands are documented in the
[Codex adapter](../adapters/harnesses/codex.md#setup-isolated-lifecycle).

```text
1. Open Claude Code in your tracker repo (or any directory).
2. If you consume the framework as a gitignored snapshot managed
   by `setup` (the canonical adopter pattern), run
   `/magpie-setup verify` to confirm the snapshot at
   `.apache-magpie/`, the committed `.apache-magpie.lock`, and
   the project-config files are wired correctly. Read-only —
   surfaces gaps, never auto-fixes.
3. Run /magpie-setup:isolated-setup-install — guided first-time install of
   the secure-agent setup (sandbox, hooks, status line,
   clean-env wrapper, and — if you sign and authenticate with a
   hardware key — its touch policy and the touch overlay).
4. Run /magpie-setup:isolated-setup-verify — confirms ✓/✗/⚠ for every piece
   of the secure-agent setup.
5. When you want to be on the framework's latest: on the
   marketplace install, run `/plugin marketplace update
   apache-magpie`, which updates the installed plugins too; on
   the pinned-snapshot fallback, run `/magpie-setup update` instead
   — pulls your local magpie checkout to origin/main with
   --ff-only, refuses to touch a dirty working tree, surfaces what
   arrived. Either way, then run
   /magpie-setup:isolated-setup-update to surface user-side drift the
   upgrade introduced (new permissions.deny entries,
   user-scope script copies older than the framework, pinned
   tool bumps that warrant a host install).
6. Optional: if you maintain a private dotfile-style sync repo
   per
   [Syncing user-scope config across machines](#syncing-user-scope-config-across-machines),
   run /magpie-setup:shared-config-sync to push local edits to the remote
   so other machines pick them up.
```

The skills are at
[`setup/verify.md`](../../plugins/magpie-setup/skills/setup/verify.md),
[`setup-isolated-setup-install`](../../plugins/magpie-setup/skills/isolated-setup-install/SKILL.md),
[`setup-isolated-setup-verify`](../../plugins/magpie-setup/skills/isolated-setup-verify/SKILL.md),
[`setup/update.md`](../../plugins/magpie-setup/skills/setup/update.md),
[`setup-isolated-setup-update`](../../plugins/magpie-setup/skills/isolated-setup-update/SKILL.md),
[`setup-shared-config-sync`](../../plugins/magpie-setup/skills/shared-config-sync/SKILL.md).
Each skill references back into the canonical sections of this
document rather than duplicating them, so anything the skill walks
you through has a longer-form section here you can read for
context.

### Manual Claude Code path (if you do not want the agent-guided path)

The same flow, condensed to commands you run yourself:

```bash
# 1. Pinned system tools (Linux only — macOS uses built-in
#    Seatbelt). Exact distro commands and version pins are in
#    `tools/agent-isolation/pinned-versions.toml`; canonical
#    section: "Required tools" below. claude-code is unpinned —
#    always install the latest for the newest security fixes.
sudo apt-get install --no-install-recommends \
    bubblewrap=0.13.1-* socat=1.8.1.3-*
npm install -g --no-save @anthropic-ai/claude-code@latest

# 2. Project-scope `.claude/settings.json`. Copy the framework's
#    sandbox / permissions.deny / permissions.ask / allowedDomains
#    blocks into your tracker repo's `.claude/settings.json`.
#    Section: "The framework's own .claude/settings.json" below.

# 3. The clean-env wrapper. Copy `agent-iso.sh` once into
#    `~/.config/apache-magpie/` and source that copy from your rc
#    file (never a checkout or `~/.cache/apache-magpie/`, which agents
#    can write), optionally alias `claude=claude-iso`. Section: "The
#    clean-env wrapper" below.

# 4. User-scope hooks. Install `sandbox-bypass-warn.sh`,
#    `sandbox-error-hint.sh`, and `sandbox-status-line.sh` from the
#    magpie-security-tools plugin into `~/.claude/scripts/`, wire them into `~/.claude/settings.json`
#    under `PreToolUse`, `PostToolUse`, and `statusLine`.
#    Sections: "Sandbox-bypass visibility hook",
#    "Sandbox-error hint hook", and "Sandbox-state status line"
#    below. Add `gpg-touch-overlay.sh` too if your signing key
#    asks for a touch — section "Hardware-key touch overlay" —
#    and set that touch policy on the key's signing slot (and
#    none on the ssh authentication slot) per "Hardware security
#    keys".

# 5. Verify the install actually denies what it claims to —
#    section "Verification" below has both a three-line Bash
#    check and the agent-guided form.
```

Both Claude Code paths converge on the same end state: a sandboxed Claude Code
session that cannot read `~/.aws/`, cannot exfiltrate via `curl`,
runs Bash subprocesses inside bubblewrap (Linux) or Seatbelt
(macOS), and visibly flags `sandbox` / `NO SANDBOX` / bypass
attempts in the terminal so an unprotected session cannot drift
unnoticed.

The equivalent Codex end state uses `workspace-write`, network disabled,
and native exec-policy decisions; see the
[Codex security model](../adapters/harnesses/codex.md#security-model).

The rest of this document is the long-form reference behind each
of those steps. If you used the agent-guided path, you can read
sections on demand when a skill points you at one for more
detail.

## Required tools

The **sandbox primitives** (`bubblewrap`, `socat`) are pinned with a
**per-tool cooldown** before the framework adopts a new upstream
release — same convention as the `[tool.uv] exclude-newer = "7 days"`
setting in [`pyproject.toml`](../../pyproject.toml) and the weekly Dependabot
updates in [`.github/dependabot.yml`](../../.github/dependabot.yml).
Default cooldown is 7 days; individual tools can override via
`cooldown_days = N` in the manifest when their release stream
warrants it. These are low-level sandbox building blocks where
reproducibility and settle-time matter more than chasing the newest
build.

The **agent harness** (`claude-code`) is deliberately **not** pinned.
The secure setup installs `@anthropic-ai/claude-code@latest` because
each release carries the newest permission-rule, sandbox, and
prompt-injection fixes — pinning the runtime to an older build would
*increase* the framework's security lag, not reduce it. Always run
the latest.

The current pins live in machine-readable form in
[`tools/agent-isolation/pinned-versions.toml`](../../tools/agent-isolation/pinned-versions.toml):

| Tool | Pinned version | Released | Cooldown | Purpose |
|---|---|---|---|---|
| `bubblewrap` | 0.13.1 | 2026-10-14 | 1d | Linux user-namespace sandbox (filesystem layer). Required on Linux; macOS uses Seatbelt instead. |
| `socat` | 1.8.1.3 | 2026-06-26 | 7d (default) | TCP relay for the sandbox network allowlist. Linux only. |
| `claude-code` | *(unpinned — `@latest`)* | — | none | Agent harness. Installed at the latest release so it always carries the newest permission-rule / sandbox / prompt-injection fixes; not in the pin manifest. |

The pin date floor (`pinned_at` in the manifest) is the day the
manifest was last touched; it is the framework's promise that every
version above had at least its tool's cooldown to settle before
being adopted.

### Install commands

For development of this framework checkout, prepare the token-count vocabulary
once from a terminal outside the isolated agent, at the repository root:

```bash
uv run --project tools/skill-token-count skill-token-count --prepare-tokenizer
```

This explicit installation step verifies the vocabulary checksum and stores it
under `~/.cache/apache-magpie/tiktoken/`. The token-count hook then reads that
cache without requiring a new sandbox network allowance. See the
[tool prerequisites](../../tools/skill-token-count/README.md#prerequisites)
for offline provisioning. Adopter snapshots that do not run the framework's
development hooks do not need this step.

The exact commands are also in `pinned-versions.toml` under each
tool's `install.<distro>` field; below is the one-line view per
distro. Choose whichever applies to your host.

**Debian / Ubuntu (apt)**:

```bash
sudo apt-get update
sudo apt-get install --no-install-recommends \
    bubblewrap=0.13.1-* \
    socat=1.8.1.3-*
```

> **Distro packages lag the pin.** The pinned `bubblewrap 0.13.1`
> is newer than most distributions package, so the `apt` / `dnf`
> lines above resolve only once your distribution ships it. Until
> then, build it from the
> [release tarball](https://github.com/containers/bubblewrap/releases/tag/v0.13.1)
> (`meson setup _build && meson compile -C _build && sudo meson install -C _build`),
> or install the distribution's own `bubblewrap` and accept the same
> LTS trade-off documented in the Ubuntu Noble shortcut below — the
> sandbox flags don't depend on a specific bubblewrap version (the
> `denyRead`/`allowRead` API has been stable since `0.6.x`).
> On Debian, an adopter reported the `0.11.x` line not working on
> **bookworm**, so run the secure setup on **trixie** (or newer).

**Fedora / RHEL (dnf)**:

```bash
sudo dnf install \
    bubblewrap-0.13.1 \
    socat-1.8.1.3
```

**macOS**: bubblewrap is not needed (Seatbelt is built in); socat is
optional. If you want socat, `brew install socat` (current Homebrew
version, no pin enforced — Homebrew rolls forward, so the
"7-day cooldown" promise is best-effort here).

**Claude Code** (unpinned — always the latest for the newest security fixes):

```bash
# npm distribution (the only stable channel today)
npm install -g --no-save @anthropic-ai/claude-code@latest
```

### Distro-specific shortcut — Linux Mint 22.x / Ubuntu 24.04 Noble

The pinned versions above (bubblewrap `0.13.1`, socat `1.8.1.3`) are
the *upstream* releases that have aged past the framework's 7-day
cooldown. **They are not in Ubuntu Noble's main repos** — Noble
ships `bubblewrap 0.9.0` (`0.9.0-1ubuntu0.3`) and
`socat 1.8.0.0` (`1.8.0.0-4build3`).

Both Noble-shipped versions pre-date the framework's pins by months
and are well past the 7-day cooldown, so they're a legitimate
adopter choice on Mint 22.x / Ubuntu 24.04. The trade-off is the
usual LTS one: older feature set, but no source build required,
and security backports flow through Ubuntu's standard update
channel.

If you accept the trade-off, install via apt:

```bash
sudo apt-get update
sudo apt-get install --no-install-recommends \
    bubblewrap=0.9.0-1ubuntu0.3 \
    socat=1.8.0.0-4build3
```

The framework's `.claude/settings.json` works unchanged — the
sandbox flags don't depend on a specific bubblewrap version (the
`denyRead`/`allowRead` API has been stable since `0.6.x`).

The framework's `tools/agent-isolation/check-tool-updates.sh` will
still report upstream `0.13.1` / `1.8.1.3` as the pinned versions —
that's the manifest's view of what's *upstream-current*, not what
your distro shipped. If you want to silence the drift, override the
manifest locally with a `pinned-versions.local.toml` (gitignored)
declaring the Noble versions; the script's manifest-precedence
follows the same `*.local` convention as Claude Code's
`settings.local.json`.

> **Why this is documented as a separate "shortcut" rather than
> the canonical path.** The framework's default pin tracks the
> upstream release stream, not any specific distro. Adopters on
> distros that ship recent versions (Arch, Fedora rolling, NixOS
> on `nixos-unstable`) can install the upstream-pinned versions
> directly from their package manager. Adopters on LTS distros
> like Mint / Ubuntu Noble use this shortcut. The two paths
> converge — once Noble's next LTS adopts a newer bubblewrap, this
> section retires.

### Bumping a pinned version

This applies to the **pinned sandbox primitives** (`bubblewrap`,
`socat`) only — `claude-code` is unpinned and tracks `@latest`, so
there is nothing to bump for it (to move its `min_version` floor, see
[Raising the claude-code floor](#raising-the-claude-code-floor) below).
When an upstream primitive release has aged past the tool's 7-day
cooldown and you want to adopt it:

1. Run `tools/agent-isolation/check-tool-updates.sh`. It compares the
   pinned versions to upstream and prints an "upgrade candidate" line
   for any tool whose latest aged-past-cooldown release is newer than
   the pin.
2. Read the upstream release-notes / CHANGELOG for the tool. Don't
   bump on a "performance improvements" entry — wait for a feature
   you actually want or a security fix.
3. Edit `tools/agent-isolation/pinned-versions.toml`: update the
   tool's `version` and `released` fields, then update the top-level
   `pinned_at` field to today's date.
4. Update the install commands in this document if the distro
   package version string has shifted.
5. Open the bump as its own PR with a one-paragraph rationale.

The check script is idempotent and side-effect-free — it never edits
the manifest, never installs anything, never opens a PR.

### Raising the claude-code floor

`claude-code` carries a `min_version` **floor** instead of a pin. It
is not a version to install (installs are always `@latest`) — it is
the oldest release whose permission-rule / sandbox / prompt-injection
semantics the secure setup relies on. `setup-isolated-setup-verify`
check 5 **hard-fails** when the setup is driven from Claude Code and
the running claude-code is below the floor: the run stops rather than
certifying a setup whose guarantees may not hold on an older runtime.

Raise the floor only when the framework starts to *depend* on
behaviour introduced by a newer release (a new permission-rule field,
a sandbox flag, a prompt-injection mitigation the skills assume):

1. Edit `min_version` (and `released`) in the `[tools.claude-code]`
   table of `tools/agent-isolation/pinned-versions.toml`.
2. Note in the PR which framework behaviour now requires the higher
   floor, so adopters understand why their below-floor runtime is
   being rejected.

CI's `check-claude-floor` hook ([`tools/dev/check-claude-floor.py`](../../tools/dev/check-claude-floor.py)) validates the marketplace and every plugin with the release that `min_version` names.
It reads `min_version` on every run, so the pull request that raises the floor also checks that the new floor release loads them.

Because the floor is a hard failure, raising it is a breaking change
for adopters still on an older runtime — they must upgrade to
`@latest` (which they should be doing anyway) before the setup will
verify.

The floor is **2.1.349**, the first release that does not load a plugin a project's committed `enabledPlugins` names until the contributor installs it.
Older releases load it as soon as the folder is trusted.
[Team adoption](team-adoption.md#what-a-contributor-gets-on-clone) tells each contributor to install the recommended plugins, so every supported release behaves the way that page describes.

The floor also covers two older needs.
2.1.281 is the first release that reads `AGENTS.md` natively in every session.
Magpie keeps its agent instructions in `AGENTS.md` only, with no `CLAUDE.md` beside it.
2.1.277 reads `AGENTS.md` too, except on a third-party provider such as Amazon Bedrock or with telemetry disabled, where it still reads `CLAUDE.md` files only
([Claude Code → AGENTS.md](https://code.claude.com/docs/en/memory#agents-md)).
2.1.281 is also the first release whose `claude plugin validate` accepts Magpie's hook modules.

### Wiring the check script into a weekly routine

The framework's `/schedule` slash-command lets you wire the check
script into a recurring agent without leaving Claude Code:

```text
/schedule weekly run tools/agent-isolation/check-tool-updates.sh
                  and surface upgrade candidates
```

The scheduled agent runs in the same secure setup the rest of the
framework uses, so it has no special access to install the upgrade
itself — the surfaced candidates are a *proposal*, and the framework
maintainer's deliberate confirmation (per step 5 above) is what
actually lands the bump.

## The framework's own `.claude/settings.json`

The framework dogfoods the secure config in two layers: the committed
floor [`.claude/settings.json`](../../.claude/settings.json) (the sandbox,
every `deny` and `ask` rule, the plugin wiring, the vetted-ops read path and
the adopted families' MCP tools) and the local template
[`tools/agent-isolation/claude-settings.local.template.json`](../../tools/agent-isolation/claude-settings.local.template.json),
which each contributor reconciles into `.claude/settings.local.json`
([CONTRIBUTING.md → Agent settings](../../CONTRIBUTING.md#agent-settings)).
The full block below is the two merged, annotated.

```jsonc
{
  // No `env` block here. Sandboxed podman / docker calls go through the
  // container gateway (tools/container-gateway), but CONTAINER_HOST /
  // DOCKER_HOST have to name its sockets by ABSOLUTE path — the CLIs do
  // not resolve a project-relative `unix://./…` value against the cwd —
  // and an absolute path is per-machine. So they live in the gitignored
  // `.claude/settings.local.json` alongside the matching
  // `allowUnixSockets` entries, not here. See "Container gateway" below.
  "sandbox": {
    "enabled": true,
    // `excludedCommands` runs the listed commands OUTSIDE the sandbox.
    // `gh` authenticates via the OS keyring (and `~/.config/gh`), which the
    // sandbox blocks — so a sandboxed `gh` fails with a keyring / "not
    // logged in" error. Excluding it lets `gh` use the real host auth. Its
    // write / destructive subcommands are still gated by the
    // `permissions.ask` rules below, and `gh auth token` / `gh auth refresh`
    // stay in `permissions.deny` so the token can never be dumped. This is
    // what makes the "`gh` is sandbox-bypassed" note under `credentials`
    // below actually hold. The exclusion only applies when every part of
    // a Bash invocation is `cd …` or `gh …` — a pipe, `$(…)`, a loop, or
    // any file redirection puts `gh` back in the sandbox, where it fails
    // with `x509: OSStatus -26276`. Details, the `gh tofile` alias
    // workaround, and the upstream report (anthropics/claude-code#95532)
    // are in sandbox-troubleshooting.md → "`gh` fails with TLS …".
    // The adversarial-review tool runs other models' CLIs, which need network
    // access and their own credentials (~/.codex, ~/.copilot, ~/.gemini/antigravity-cli,
    // ~/.grok, ~/.claude). Only its single-line, installed-plugin form is excluded;
    // it keeps its permission prompt (no `allow`), and the plugin cache is
    // `Edit`-denied below. See the isolated-setup-install skill, Step R.
    // The vetted-ops READ dispatcher calls `gh` and the network, so it runs
    // outside the sandbox too, started through the vetted-op launcher. The
    // launcher points uv at the protected cache under
    // ~/.local/share/apache-magpie/vetted-ops/uv-cache, which the sandbox
    // cannot write, so a sandboxed command cannot change what it runs.
    // The vetted-ops WRITE dispatchers (`vetted-op-tracker`, the two batch entry points, `vetted-op`) are
    // excluded for the same reason: their writes need a gh that can verify
    // TLS, and a sandboxed `vetted-op` cannot even read ~/.claude/magpie to
    // start. Each operation is a fixed gh argv built from the catalogue, with
    // bodies read only from the workspace, so the exclusion exposes less than
    // the bare `gh *` above. Both keep their `ask` below, never `allow`: the
    // prompt is the gate on every write (sandbox-lint enforces the pairing).
    // `vetted-op-git` is excluded because what it does cannot happen inside:
    // an SSH push gets no TCP through the sandbox's proxy, and a linked
    // worktree's administrative directory is read-only there. It keeps its
    // `ask` too (see "Git operations the sandbox blocks" below).
    // Only the approved cloud dispatcher may reach the provider profiles.
    // Keep the provider CLIs themselves denied and the dispatcher on ask.
    // The adversarial-review tool runs the reviewer CLIs, which need network
    // and their own credentials. Like the vetted-ops entries, it names the
    // fixed link its plugin's SessionStart hook maintains, never a `*` where
    // the plugin version sits: that would also match `uv` options spliced in
    // at that position and run them unsandboxed.
    // cve-tool reads the CVE tool's session under ~/.config/apache-magpie,
    // which the sandbox denies, so it runs outside the sandbox from the fixed
    // link the magpie-security-tools SessionStart hook keeps on the plugin's
    // tools/ (never the writable ~/.cache/apache-magpie/framework copy). It
    // allocates, pushes and publishes CVE records, so every call keeps its
    // `ask` below, reads included (sandbox-lint enforces the pairing).
    // Both start through a launcher of their own, like the vetted-ops one,
    // each on its own cache under ~/.local/share/apache-magpie.
    "excludedCommands": [
      "gh *",
      "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *",
      "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label *",
      "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker *",
      "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch *",
      "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch-unprompted *",
      "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git *",
      "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud *",
      "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op *",
      "~/.claude/magpie/adversarial-review/launcher/adversarial-review *",
      "~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool *"
    ],
    // The `lychee` link-check hook runs in OFFLINE mode (`offline =
    // true` in `.lychee.toml`): it validates only local cross-file and
    // anchor references and never fetches remote URLs, so it makes no
    // network calls and needs no in-sandbox TLS at runtime. This
    // sidesteps a macOS-26 issue where the sandbox's CONNECT proxy is
    // incompatible with SecureTransport (the `native-tls` stack the
    // cargo/brew lychee links): online link checks fail every external
    // URL with `OSStatus -26276` even though the certs are valid and
    // `enableWeakerNetworkIsolation` is set. Building lychee still
    // needs the rust toolchain (see the `~/.cache/` +
    // `*.crates.io`/`static.rust-lang.org` entries below); only its
    // *runtime* network use is eliminated.
    "filesystem": {
      "denyRead": [
        "~/",                         // default-deny the entire home dir for Bash subprocesses
        "~/.gnupg/private-keys-v1.d", // gpg's secret keys stay denied under the ~/.gnupg/ read below; signing goes through gpg-agent, which reads them itself
        "~/.gnupg/openpgp-revocs.d",  // gpg's revocation certificates, which could revoke your signing key
        "~/.gnupg/secring.gpg",       // the secret keyring of gpg before 2.1, which newer versions leave in place
        "~/.config/git/credentials",  // credential files inside the directories opened below
        "~/.cache/huggingface/token", "~/.cache/huggingface/stored_tokens",
        "~/.local/share/uv/credentials"
      ],
      "allowRead": [
        ".",                          // the project tree (cwd)
        "~/.gitconfig",               // git's user.name / user.email
        "~/.config/git/",             // git's per-host config
        "~/.cache/",                  // dev tool caches (uv HTTP cache, prek logs, ruff/mypy caches, and prek's own rustup + CARGO_HOME for the `lychee` rust hook)
        "~/.local/share/uv/",         // uv's tool venvs (prek, etc.)
        "~/.local/bin/",              // uv-installed tool entry points
        "~/.docker/bin/",             // Docker Desktop's `docker` CLI (macOS); the rest of ~/.docker stays denied
        "~/.docker/cli-plugins/",     // `docker compose` / `docker buildx` plugin binaries
        "~/.gnupg/",                  // gpg keyring reads (needed for signing, not sufficient on Linux — see sandbox-troubleshooting.md)
        "/run/user/*/gnupg/",         // gpg-agent socket dir (see "agent appears unreachable" in sandbox-troubleshooting.md)
        "~/.ssh/id_ed25519_sk.pub"    // ONLY with `gpg.format=ssh`: the public half git hands to `ssh-keygen -Y sign`. Use the file `git config user.signingkey` names (see sandbox-troubleshooting.md)
      ],
      "allowWrite": [
        "~/.cache/"                   // uv's sandbox-only cache, prek log + state, ruff/mypy caches, prek's rustup toolchains + cargo registry
        // never ~/.local/share/uv/: readable only — its interpreters and tool venvs run outside the sandbox (see "Host-only uv state")
      ]
    },
    "network": {
      // Linux ignores allowUnixSockets and blocks every AF_UNIX socket; the gateway and
      // ssh-agent signing need a per-machine `allowAllUnixSockets: true` there, never
      // without the host-socket denyRead entries in "Linux needs allowAllUnixSockets" below.
      "allowUnixSockets": [        // macOS only (ignored on Linux): sockets a sandboxed Bash may connect(2) to. A read entry alone lets it stat the file, not talk to it.
        "/Users/<you>/.gnupg/S.gpg-agent.ssh"   // gpg-agent's ssh socket — needed for signed commits and pushes over ssh; absolute path (see "SSH agent / Yubikey appears unreachable" in sandbox-troubleshooting.md)
        // Per project, local settings (`.claude/settings.local.json`,
        // added by hand — see "Container gateway" below) carry the
        // container gateway's own sockets here as absolute paths, so a
        // sandboxed podman / docker CLI can connect(2) to them:
        //   "<project>/.apache-magpie-local/run/podman.sock",
        //   "<project>/.apache-magpie-local/run/docker.sock"
        // (or "<git-common-dir>/apache-magpie/run/<worktree-id>/{podman,docker}.sock"
        // for a project that has not adopted Magpie)
        // never the daemon socket itself: that is host access, see sandbox-troubleshooting.md
      ],
      "allowedDomains": [
        // ASF-only domains are not generic defaults. The reviewed
        // claude-settings.asf.fragment.json is selected through
        // setup_preflight.organization_network for explicit ASF projects.
        // General-purpose hosts the framework legitimately reaches
        "github.com", "api.github.com", "api.bitbucket.org",
        "raw.githubusercontent.com",
        "objects.githubusercontent.com", "codeload.github.com", "uploads.github.com",
        "pypi.org", "files.pythonhosted.org",
        "cve.org", "www.cve.org", "cveawg.mitre.org", "api.osv.dev",
        // `*.crates.io` + `static.rust-lang.org` let the `lychee` rust
        // hook bootstrap a rustup toolchain and `cargo install` lychee
        // on first run: prek downloads `rustup-init` from
        // static.rust-lang.org (see `crates/prek/src/languages/rust/rustup.rs`),
        // installs it plus the `stable` toolchain under
        // `~/.cache/prek/tools/rustup/`, and points CARGO_HOME at
        // `~/.cache/prek/cache/cargo/` — so the existing `~/.cache/`
        // entries cover it and the user's own `~/.rustup` / `~/.cargo`
        // are never read or written. Crate deps come from crates.io. These
        // are the ONLY hosts lychee needs: it runs offline (see
        // `.lychee.toml`), so it never fetches the external URLs the
        // docs link to — the wildcard link-target hosts that used to
        // live here (`*.apache.org`, `*.nist.gov`, `lychee.cli.rs`, …)
        // were removed when the hook went offline.
        "*.crates.io", "static.rust-lang.org",
        // The prek toolchains for the node and python hooks, so a
        // sandboxed `prek run` can build its hook envs the way CI does:
        // `nodejs.org` serves the Node that `default_language_version`
        // pins when the system one differs, `registry.npmjs.org` the
        // packages `language: node` hooks install (markdownlint-cli2's
        // deps, the Claude Code CLI behind `check-claude-mods`), and
        // `releases.astral.sh` the uv and managed-Python builds that
        // prek and uv fetch. Build-time downloads only, all from the
        // tools' official release hosts.
        "registry.npmjs.org", "nodejs.org", "releases.astral.sh"
      ],
      // Lets native-TLS CLI tools (lychee — and, per the schema, gh /
      // gcloud / terraform) verify TLS through the sandbox's
      // TLS-terminating proxy; without it lychee fails every external
      // link with `failed to verify TLS certificate`. Documented
      // trade-off: "reduces security — opens a potential
      // data-exfiltration vector through the trustd service." No-op
      // outside the sandbox (e.g. CI). macOS-only.
      "enableWeakerNetworkIsolation": true
    },
    // `sandbox.credentials` (claude-code 2.1.187+) is the only layer
    // that protects secret ENVIRONMENT VARIABLES — `denyRead` and the
    // `permissions.deny[Read(...)]` rules are filesystem-only and do
    // NOT stop a sandboxed command from reading `$ANTHROPIC_API_KEY`
    // or dumping `env`. `mode: "deny"` unsets the var for sandboxed
    // commands only; the unsandboxed agent process keeps its own auth,
    // and sandbox-bypassed commands (e.g. `gh`, which reads
    // ~/.config/gh) are unaffected. Credential FILES are already
    // covered by `denyRead: ["~/"]`, so only `envVars` is listed here.
    // (`mode: "mask"` + `injectHosts` is the alternative: keep the var
    // usable only for connections to named hosts — not needed here.)
    "credentials": {
      "envVars": [
        { "name": "ANTHROPIC_API_KEY", "mode": "deny" },
        { "name": "ANTHROPIC_AUTH_TOKEN", "mode": "deny" },
        { "name": "CLAUDE_CODE_OAUTH_TOKEN", "mode": "deny" },
        { "name": "GH_TOKEN", "mode": "deny" },
        { "name": "GITHUB_TOKEN", "mode": "deny" },
        { "name": "AWS_ACCESS_KEY_ID", "mode": "deny" },
        { "name": "AWS_SECRET_ACCESS_KEY", "mode": "deny" },
        { "name": "AWS_SESSION_TOKEN", "mode": "deny" },
        { "name": "NPM_TOKEN", "mode": "deny" },
        { "name": "TWINE_PASSWORD", "mode": "deny" }
      ]
    }
  },
  "permissions": {
    "allow": [
      // No `gh api graphql` allow: a GraphQL call can write (a mutation) and a
      // command prefix cannot tell a query from one, so raw `gh api graphql`
      // always prompts. Bounded GraphQL reads belong in vetted-ops reads, which
      // run without a prompt; a skill's direct GraphQL read prompts each time.
      // No other `gh api` allow either: a `*` also matches the options after
      // the path. The roster and ancestry reads have vetted operations, which
      // run without a prompt: `vetted-op-read … collaborators` and
      // `vetted-op-read … compare <base> <head>`.
      // Read-only gh, allow-listed so they run without a prompt. Every
      // write/destructive gh subcommand, and every write-shaped `gh api`, is
      // on ask below; anything in neither list falls to the mode's default.
      "Bash(gh pr view *)", "Bash(gh pr list *)", "Bash(gh pr diff *)", "Bash(gh pr checks *)",
      "Bash(gh issue view *)", "Bash(gh issue list *)",
      "Bash(gh repo view *)", "Bash(gh repo list *)",
      "Bash(gh run view *)", "Bash(gh run list *)", "Bash(gh run watch *)",
      "Bash(gh workflow view *)", "Bash(gh workflow list *)",
      "Bash(gh release view *)", "Bash(gh release list *)",
      "Bash(gh label list *)", "Bash(gh cache list *)",
      "Bash(gh search *)", "Bash(gh auth status)",
      // The vetted-ops READ dispatcher. Safe to `allow` rather than `ask`
      // because it refuses every write operation before it consults policy or
      // --caller, so no argv can talk it into a mutation. The write dispatcher
      // (`vetted-op`) is deliberately NOT here — it is in `ask` below.
      // Allowlisting it on the strength of a read-only *caller name* would
      // grant the whole catalogue, because --caller is chosen by the caller.
      // The rules name the fixed path ~/.claude/magpie/vetted-ops, which the
      // plugin's SessionStart hook points at the installed version. Never glob
      // the version in the plugin-cache path instead: a `*` also matches
      // spaces, so it would approve (and, excluded, run unsandboxed) a command
      // with extra `uv` options spliced in at that position.
      // This rule is the committed half of an imperative: no vetted-op-read
      // call may ever prompt. It names the launcher, which points uv at the
      // protected cache the sandbox cannot write. See "Read-only vetted ops
      // never prompt" below.
      "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)",
      // The one write dispatcher on allow: it adds or removes one upstream
      // label and refuses every label a guard matches (CI, test, merge,
      // release, backport, deploy, and the policy's own guards), even a listed
      // one, so a label that makes the forge act still goes through
      // `vetted-op` and its prompt. Move it to `ask` to confirm every label.
      "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label *)",
      // Read-only MCP tools the security skills call on every sync / import /
      // triage run. Without these, each read of a named thread or message
      // prompts, and a bulk sync fans out into hundreds of prompts. Whole-mailbox
      // and whole-list searches stay off this list, as do write tools (drafts,
      // logins, label/thread mutations): these sessions read untrusted reports,
      // so the operator sees those calls.
      "mcp__ponymail__get_thread", "mcp__ponymail__get_email",
      "mcp__ponymail__get_source", "mcp__ponymail__list_lists", "mcp__ponymail__list_restrictions",
      "mcp__ponymail__auth_status",
      "mcp__claude_ai_Gmail__get_thread", "mcp__claude_ai_Gmail__get_message",
      "mcp__claude_ai_Gmail__list_drafts", "mcp__claude_ai_Gmail__get_draft",
      "mcp__gmail-plaintext__check_auth",
      "mcp__apache-projects__get_committee", "mcp__apache-projects__get_group_members",
      "mcp__apache-projects__get_person", "mcp__apache-projects__search_people",
      "mcp__apache-projects__project_stats", "mcp__apache-projects__get_releases",
      "mcp__apache-projects__get_repositories", "mcp__apache-projects__list_committees",
      "mcp__apache-projects__search_projects",
      // Read-only fetches of public registries the skills consult: cve.org
      // publication state and PyPI release detection.
      "WebFetch(domain:cveawg.mitre.org)", "WebFetch(domain:pypi.org)"
    ],
    "deny": [
      "Read(~/.aws/**)", "Read(~/.ssh/**)", "Read(~/.netrc)",
      "Read(~/.git-credentials)",               // git's plain-text credential store (`credential.helper store`)
      "Read(~/.config/git/credentials)",        // the same store's second default file
      "Read(~/.cache/huggingface/token)", "Read(~/.cache/huggingface/stored_tokens)",  // the Hugging Face client's tokens
      "Read(~/.npmrc)", "Read(~/.pypirc)",      // npm and PyPI upload tokens
      "Read(~/.codex/auth.json)", "Read(~/.claude/.credentials.json)", "Read(~/.config/goose/secrets.yaml)",  // other harnesses' sign-ins and keys
      "Read(~/.gemini/antigravity-cli/antigravity-oauth-token-unified)", "Read(~/.gemini/antigravity-cli/antigravity-oauth-token-unified-session)",  // Antigravity's sign-in on Linux without a keyring
      "Edit(~/.cache/huggingface/token)", "Edit(~/.cache/huggingface/stored_tokens)",  // under the ~/.cache/ write grant, so writes are denied too
      "Read(~/.local/share/uv/credentials/**)", // uv's credentials store (`uv auth login`)
      "Read(~/.ponymail-mcp/**)",               // the PonyMail MCP server's session
      "Read(~/.subversion/auth/**)",            // Subversion's saved passwords
      "Read(~/.docker/**)", "Read(~/.kube/**)",
      "Read(~/.config/gh/**)",                  // neither the agent nor sandboxed bash; only the excluded `gh` reads it
      "Read(~/.config/apache-magpie/**)",      // includes Gmail OAuth and the dedicated cloud profiles
      "Edit(~/.config/apache-magpie/**)",
      "Edit(~/.aws/**)", "Edit(~/.config/gcloud/**)", "Edit(~/.azure/**)",
      "Edit(~/.config/apache-magpie/local-tracker-parsers.json)", // the user's custom-parser confirmations: only `trust-parser`, run by the user, writes them
      "Read(~/.config/gcloud/**)", "Read(~/.azure/**)",
      "Read(~/.config/uv/uv.toml)",             // the host-only uv cache-dir: unreadable inside the sandbox, so sandboxed uv keeps its own cache (see "Host-only uv state")
      "Edit(~/.config/uv/**)",
      "Edit(~/.cache/ponymail-attachments/**)",  // PonyMail save_attachments root: readable in the sandbox, written only by the MCP server
      "Edit(~/.cache/node/**)", "Edit(~/.cache/gitstatus/**)",  // Corepack and gitstatus: caches your own shell and tools run code from
      "Edit(~/.cache/p10k-*)", "Edit(~/.cache/p10k-*/**)",      // the Powerlevel10k prompt scripts your shell sources
      // On Linux the sandbox applies only a trailing `/**`, so with Powerlevel10k there also add, with your user name,
      // "Edit(~/.cache/p10k-instant-prompt-<user>.zsh)" and "Edit(~/.cache/p10k-<user>/**)" to your user settings.
      "Read(//**/.env)", "Read(//**/.env.local)", "Read(//**/.env.*.local)",
      "Read(~/.gnupg/private-keys-v1.d/**)",   // gpg's secret keys, for the agent's own file tools (denyRead above covers Bash)
      "Read(~/.gnupg/openpgp-revocs.d/**)",    // gpg's revocation certificates
      "Read(~/.gnupg/secring.gpg)",            // the secret keyring of gpg before 2.1
      "Bash(curl *)", "Bash(wget *)",           // network egress via Bash bypasses the sandbox proxy
      "Bash(aws *)", "Bash(gcloud *)", "Bash(az *)", "Bash(kubectl *)",
      "Bash(docker login *)", "Bash(npm publish *)",
      "Bash(pip install --upgrade *)", "Bash(uv self update *)",
      "Bash(gh auth token*)", "Bash(gh auth refresh*)",  // gh runs unsandboxed (excludedCommands), so deny the two subcommands that would print/rotate the token
      // The vetted-ops exclusion. The read dispatcher's `allow` rests on the
      // catalogue's shape — which operations exist and which of them write —
      // so the catalogue must not be editable by the agent that calls it.
      // It gets two layers: these rules, and sitting outside every
      // sandbox.filesystem.allowWrite root.
      // The policy TOML gets one, because it lives inside the adopter repo and
      // is therefore sandbox-writable. That is tolerable only because the read
      // dispatcher ignores policy when refusing writes: editing the policy can
      // widen which repo is READ, never turn a read into a write.
      // One rule per surface, not two: `Edit(path)` is the path rule for
      // every file-writing tool (Write and NotebookEdit included), and a
      // `Write(path)` rule is not matched by the file permission check at all.
      "Edit(~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**)",
      "Edit(~/.claude/magpie/**)",
      "Edit(.apache-magpie-overrides/tools/vetted-ops/**)",
      "Edit(//**/.apache-magpie-overrides/tools/vetted-ops/**)",  // any directory discovery could start from, not only this project
      "Edit(~/.config/apache-magpie/vetted-ops/**)",  // the approved policies the dispatchers act on
      "Edit(~/.config/husky/**)",                     // husky init.sh sourced before repository hooks
      "Edit(~/.local/share/apache-magpie/**)",        // staged agent-guard engines and their `current` pointers (snapshot installs)
      "Edit(//**/.git/**/apache-magpie/tools/vetted-ops/**)",
      "Edit(//**/.svn/apache-magpie/tools/vetted-ops/**)",
      "Edit(//**/.apache-magpie-local/tools/vetted-ops/**)",
      // The adversarial-review tool runs unsandboxed (excludedCommands above), so
      // the code it runs must not be editable by the agent that calls it.
      "Edit(~/.claude/plugins/cache/apache-magpie/magpie-adversarial-review/**)",
      // Likewise cve-tool, run outside the sandbox from the plugin's tools/.
      "Edit(~/.claude/plugins/cache/apache-magpie/magpie-security-tools/**)",
      // The adopt merge runs outside the sandbox from this plugin's copy, so
      // the agent that hands the command over must not be able to edit it.
      "Edit(~/.claude/plugins/cache/apache-magpie/magpie-setup/**)",
      // And every other Magpie plugin: their hooks run outside the sandbox too.
      "Edit(~/.claude/plugins/cache/apache-magpie/**)"
    ],
    "ask": [
      "Bash(git push *)",                        // including --force / --force-with-lease variants
      "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op *)",  // the vetted-ops WRITE dispatcher: bounded in shape, but still a remote mutation, and excluded from the sandbox above, so it keeps a confirmation
      "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker *)",  // the tracker rollup / body-field procedures: excluded from the sandbox above, so never `allow`
      "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch *)",  // checked batches of private-tracker writes: one prompt per batch, never `allow`
      "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch-unprompted *)",  // runs only a policy set to private_tracker_writes = "none"; the one batch rule an adopter on `none` may move to `allow`
      "Bash(~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool *)",  // cve-tool: excluded from the sandbox above, and it changes CVE records, so every call asks
      "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git *)",  // push / worktree moves outside the sandbox: never `allow`
      "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud *)",
      // gh WRITE subcommands, listed one by one. Claude Code evaluates deny,
      // then ask, then allow, and "a matching ask rule prompts even when a
      // more specific allow rule also matches the same call" — so a catch-all
      // `Bash(gh *)` here would force a prompt on `gh pr view` exactly as on
      // `gh pr merge`, and the read-only allow rules above would never fire.
      // A gh subcommand that appears in neither list falls through to the
      // mode's default (a prompt in default mode, the classifier in auto).
      // `gh auth token` / `refresh` are denied above (deny > ask).
      // `gh api` asks only in its write shapes. A call is a GET unless it
      // names a method (-X / --method), sends fields (-f / -F / --field /
      // --raw-field, which switch the default to POST) or a body (--input);
      // each flag is matched right after `gh api` and later, with the value
      // attached (-XPOST) or separate. A plain GET no longer prompts, and the
      // specific `gh api` GET allow rules above now take effect. GraphQL still
      // asks: it always sends `-f query=…`, and a pattern cannot tell a query
      // from a mutation (vetted-ops carries the bounded GraphQL reads).
      // `-i` (--include) asks too: it is gh api's only boolean short flag,
      // so it is the only one a write flag can be bundled behind (-iXPOST,
      // -iFquery=@q.graphql), and such a cluster matches none of the rules
      // above. Bundles start with a boolean, so this pair closes them all.
      "Bash(gh api -X*)", "Bash(gh api * -X*)",
      "Bash(gh api --method*)", "Bash(gh api * --method*)",
      "Bash(gh api -f*)", "Bash(gh api * -f*)",
      "Bash(gh api -F*)", "Bash(gh api * -F*)",
      "Bash(gh api --field*)", "Bash(gh api * --field*)",
      "Bash(gh api --raw-field*)", "Bash(gh api * --raw-field*)",
      "Bash(gh api --input*)", "Bash(gh api * --input*)",
      "Bash(gh api -i*)", "Bash(gh api * -i*)",
      "Bash(gh pr create *)",
      "Bash(gh pr comment *)",
      "Bash(gh pr review *)",
      "Bash(gh pr merge *)",
      "Bash(gh pr close *)",
      "Bash(gh pr reopen *)",
      "Bash(gh pr edit *)",
      "Bash(gh pr ready *)",
      "Bash(gh pr lock *)",
      "Bash(gh pr unlock *)",
      "Bash(gh pr revert *)",
      "Bash(gh pr update-branch *)",
      "Bash(gh issue create *)",
      "Bash(gh issue comment *)",
      "Bash(gh issue close *)",
      "Bash(gh issue reopen *)",
      "Bash(gh issue edit *)",
      "Bash(gh issue delete *)",
      "Bash(gh issue lock *)",
      "Bash(gh issue unlock *)",
      "Bash(gh issue pin *)",
      "Bash(gh issue unpin *)",
      "Bash(gh issue transfer *)",
      "Bash(gh issue develop *)",
      "Bash(gh release create *)",
      "Bash(gh release upload *)",
      "Bash(gh release delete *)",
      "Bash(gh release delete-asset *)",
      "Bash(gh release edit *)",
      "Bash(gh workflow run *)",
      "Bash(gh workflow enable *)",
      "Bash(gh workflow disable *)",
      "Bash(gh run rerun *)",
      "Bash(gh run cancel *)",
      "Bash(gh run delete *)",
      "Bash(gh repo create *)",
      "Bash(gh repo delete *)",
      "Bash(gh repo edit *)",
      "Bash(gh repo fork *)",
      "Bash(gh repo sync *)",
      "Bash(gh repo archive *)",
      "Bash(gh repo unarchive *)",
      "Bash(gh repo rename *)",
      "Bash(gh repo set-default *)",
      "Bash(gh repo deploy-key add *)",
      "Bash(gh repo deploy-key delete *)",
      "Bash(gh repo autolink create *)",
      "Bash(gh repo autolink delete *)",
      "Bash(gh label create *)",
      "Bash(gh label delete *)",
      "Bash(gh label edit *)",
      "Bash(gh label clone *)",
      "Bash(gh cache delete *)",
      "Bash(gh secret set *)",
      "Bash(gh secret delete *)",
      "Bash(gh variable set *)",
      "Bash(gh variable delete *)",
      "Bash(gh gist create *)",
      "Bash(gh gist edit *)",
      "Bash(gh gist delete *)",
      "Bash(gh gist rename *)",
      "Bash(gh auth login *)",
      "Bash(gh auth logout *)",
      "Bash(gh auth setup-git *)",
      "Bash(gh auth switch *)",
      "Bash(gh alias set *)",
      "Bash(gh alias import *)",
      "Bash(gh alias delete *)",
      "Bash(gh extension install *)",
      "Bash(gh extension remove *)",
      "Bash(gh extension upgrade *)",
      "Bash(gh extension exec *)",
      "Bash(gh ssh-key add *)",
      "Bash(gh ssh-key delete *)",
      "Bash(gh gpg-key add *)",
      "Bash(gh gpg-key delete *)",
      "Bash(gh config set *)",
      "Bash(gh project create *)",
      "Bash(gh project edit *)",
      "Bash(gh project delete *)",
      "Bash(gh project close *)",
      "Bash(gh project copy *)",
      "Bash(gh project link *)",
      "Bash(gh project unlink *)",
      "Bash(gh project mark-template *)",
      "Bash(gh project field-create *)",
      "Bash(gh project field-delete *)",
      "Bash(gh project item-add *)",
      "Bash(gh project item-create *)",
      "Bash(gh project item-delete *)",
      "Bash(gh project item-edit *)",
      "Bash(gh project item-archive *)",
      "Bash(gh codespace *)"
    ]
  }
}
```

`~/.config/gh/` is denied to both the agent and sandboxed Bash.
The `gh` CLI needs to *use* the credential, and it does: `gh *` is in
`sandbox.excludedCommands`, so it runs outside the sandbox and reads
its own token there. No sandboxed command needs the file, and a
readable `hosts.yml` would let any unprompted sandboxed command copy
the token. `permissions.deny[Read(...)]` blocks the agent's Read tool,
and the default `denyRead: ["~/"]` blocks every sandboxed command;
`sandbox-lint` refuses an `allowRead` entry that re-opens it.

`~/.config/apache-magpie/` gets no such split: it is denied to both.
It holds the Gmail OAuth refresh token, and a sandboxed command runs
without a prompt, so a readable token plus reachable Google API hosts
would let any such command act on the user's Gmail. Drafting goes
through the `oauth-draft` MCP server instead (see
[`tools/gmail/oauth-draft/README.md` → MCP server](../../tools/gmail/oauth-draft/README.md#mcp-server)),
which Claude Code starts outside the sandbox. That is why neither
`oauth2.googleapis.com` nor `gmail.googleapis.com` is in
`allowedDomains`. The `oauth-draft-*` CLIs still work, but only
outside the sandbox: run them from the installed plugin
(`UV_CACHE_DIR="$HOME/.local/share/apache-magpie/oauth-draft/uv-cache" uvx --from ~/.claude/magpie/security-tools/gmail/oauth-draft …`), which
sandboxed commands cannot write, and approve each run. Do not add a
`sandbox.excludedCommands` entry for them. `sandbox-lint` refuses the
token path in `allowRead`.

**What the vetted-ops exclusion does and does not cover.** The `deny`
rules block the agent's own `Edit`/`Write` tools. The catalogue gets
a second, independent layer for free: the plugin cache sits outside
every `sandbox.filesystem.allowWrite` root, so a sandboxed `Bash`
call cannot write it either. The **policy TOML** lives inside the
adopter repo, which is sandbox-writable by design. Under Claude Code its
`Edit(.apache-magpie-overrides/tools/vetted-ops/**)` deny — and the
personal-layer ones for a maintainer whose project has not adopted
Magpie — is also merged into the sandbox's write-deny list, so a Bash-level write (`sed -i`, a
heredoc redirect) is refused as well. The absolute
`Edit(//**/.apache-magpie-overrides/tools/vetted-ops/**)` extends that to every
directory, since discovery starts from whatever directory a dispatcher runs in;
a symlink on the path is refused outright. A deny glob cannot stop a directory
being *renamed* into place, though, so the write dispatchers do not trust
discovery alone (see below). Harnesses without that merge have
only the tool-level deny, and must deny writes to that path in their
sandbox configuration explicitly.

This matters more since `vetted-op-tracker`: its procedures write, and the
tracker they write to comes from the policy. Rewriting the policy could
point those writes at another repository. The `ask` on
`vetted-op-tracker` is the remaining check, so keep the policy path
write-denied at both layers.

For the read dispatcher, the privilege boundary sits earlier.
`vetted-op-read` refuses a write **before** it reads
the policy, so rewriting the policy cannot convert a read into a
write; the worst it buys is pointing a read at a different
repository. Had the `allow` been written against `vetted-op` — the
write dispatcher — with a read-only *caller name* as the supposed
constraint, the policy file would have been load-bearing and its one
layer would not have been enough. `--caller` is argv, and argv
belongs to whoever runs the command.

`vetted-op-read` also acts only on the discovered policy when it is byte-for-byte your approved copy in `~/.config/apache-magpie/vetted-ops/`, and refuses `--config` when an operation runs,
so a rewritten policy changes no read until you approve it again.

`vetted-op-cloud` reads cloud settings using the approved policy for the current checkout.
Ask for confirmation on its launcher rule. Only a maintainer who has reviewed the catalogue may move that exact rule to `allow`.
The `cloud-cli` guard on `PreToolUse` refuses direct provider commands.
Keep the `cloud/` folder under `~/.config/apache-magpie/` and the providers' everyday configuration directories outside the agent's read and write grants.

`vetted-op-tracker`, `vetted-op-git` and `vetted-op` are the write-capable entry points excluded from the sandbox.
`vetted-op-git` runs the git operations a sandboxed agent cannot, from a new worktree to an open pull request (see
[vetted-ops → Git operations the sandbox blocks](../../tools/vetted-ops/README.md#git-operations-the-sandbox-blocks)),
each bounded by the approved policy's `[git]` table and the operator's own `operator-git.toml`.
`vetted-op-tracker` refuses every operation except the tracker rollup / body-field procedures before it reads the policy,
and their runner refuses any `gh` call outside `repos/<tracker>/`.
`vetted-op-tracker-batch` runs only a manifest of private-tracker writes that `vetted-op-read batch-check` printed for the user, on a tracker the forge confirms is private,
and only when the approved policy turns batching on; it always keeps its `ask`.
Its twin `vetted-op-tracker-batch-unprompted` refuses every policy not set to `[approval] private_tracker_writes = "none"`, and is the only write entry point an adopter on `none` may move to `allow`
([batch design note](../designs/2026-11-26-vetted-ops-batch-tracker-writes.md#how-approval-maps-to-harness-prompts)).
`vetted-op` runs the whole write catalogue, but each operation is a fixed `gh` argv with no shell,
parameters that may not start with `-`, and a body read only from the owner-only workspace,
so unsandboxed it reaches less than the bare `gh *` the framework already excludes.
It has to be excluded: inside the sandbox it cannot read `~/.claude/magpie/` to start,
and a sandboxed `gh` cannot verify TLS anyway.
The policy decides the workspace and the repositories both write to, so neither takes `--config` when an operation runs:
an agent-written policy could set `workspace` to `~/.ssh` (yours, mode 0700, so it passes the workspace check)
and post a key from it to a repository it chose.
Nor do they trust what discovery finds: the agent picks the working directory,
and could build a policy under another name and rename its directory into place, which no deny glob catches.
So they act only on a discovered policy that is **byte-for-byte a copy you placed in `~/.config/apache-magpie/vetted-ops/`**:
outside every sandbox-writable root and `Edit`-denied, so no sandboxed command and none of the agent's file tools can put one there.
A planted copy of an approved policy gains nothing; anything else is refused with the command to approve it.
Approve a policy yourself, in your own terminal, after reviewing it, and again after every change to it:

```bash
mkdir -p ~/.config/apache-magpie/vetted-ops && cp .apache-magpie-overrides/tools/vetted-ops/config.toml ~/.config/apache-magpie/vetted-ops/<project>.toml
```

Or, easier, from the checkout: `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-approve` shows the policy (or its diff since the last approval), asks, and writes the copy.
`<project>` names the checkout, with a digest of its path, and only that checkout's copy approves; worktrees reuse the main checkout's approval while their policy matches it, and only the main checkout's policy is approved ([the naming rule](../../tools/vetted-ops/README.md#configuration)).

The home directory comes from the password database, not `$HOME`, so `HOME=… vetted-op …` cannot move it.
Both also stay in `ask`, so every write still prompts, and `sandbox-lint` fails an exclusion without its `ask`.

**OpenCode parity.** OpenCode has no per-command sandbox exclusion, and the
[clean-env wrapper](#the-clean-env-wrapper) adds no OS-level filesystem
isolation from Magpie: it only rebuilds the environment, and `gh` runs with the
host keyring, so there is no `excludedCommands` equivalent to add. Filesystem
isolation requires a sandbox the adopter runs around the whole agent. The
"always confirm" half carries over via OpenCode's own policy:
`sandbox-lint --opencode` requires `permission.bash` to default to
`ask`/`deny` (never a blanket `allow`), so `gh` write subcommands prompt there
by default. No `opencode.json` change is needed to match the Claude config.

## Read-only vetted ops never prompt

This is an imperative of the secure setup, not a tuning option.
No invocation of the vetted-ops read dispatcher, `vetted-op-read`, may ever raise a permission prompt, in any form.
`setup-isolated-setup-install` applies the shape below (Step V), `setup-isolated-setup-verify` checks it (check 16), and `setup-isolated-setup-update` reports any drift from it as a must-fix.

**Why.**
Bulk skills fan out into background gatherer agents, and a background agent cannot surface a prompt.
Every prompt there becomes a silent denial: the gatherer's read fails, and the orchestrator gets a partial report with nothing to show that a read was refused.
A bulk sync over a few dozen trackers then returns patchy results that cannot be verified after the fact.
In the foreground the same gap is one prompt per read per tracker, which trains the operator to approve without reading.

**The required shape.**
The allow rule, the exclusions and the three deny rules may live in the committed project `.claude/settings.json` (as in the framework's own) or in user scope `~/.claude/settings.json`; sandbox-lint checks the project file whenever it names a dispatcher.
Every rule spells the launcher as the literal `~/.claude/magpie/vetted-ops/launcher/vetted-op`, the only spelling the skills and agents use.
An expanded spelling (`/home/<you>/…`, `$HOME/…`) or a checkout path (`tools/vetted-ops`) is refused by the agent-guard [`vetted-ops-spelling`](../../tools/agent-guard/README.md#guards) guard, which names the `~` command to run instead, so no per-machine absolute rule is needed.
Codex is the exception that proves the rule: its execpolicy cannot match `~`, so its own hook rewrites a lone read to the absolute path on the fly (see [Codex native rules](../../tools/vetted-ops/README.md#codex-native-rules)).

1. `permissions.allow` carries `Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)`, with the literal `~`.
2. No `permissions.ask` rule, in any scope, matches a `vetted-op-read` launcher command; a broad rule such as `Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op *)` counts.
   Claude Code evaluates deny, then ask, then allow, and a matching ask rule prompts even when an allow rule also matches.
3. `permissions.blockReadsOutsideWorkingDirectories` is `false` or absent, in every scope.
   With it on, every call prompts (the command names a `~/.claude/magpie/vetted-ops` path, which cannot be checked against the read block): the read check cannot resolve the literal `~` that the commands spell, and the skills and agents spell it that way because the `~` exclusions are written that way.
   No `allow` rule overrides that check, and listing `$HOME/.claude/magpie` in `permissions.additionalDirectories` must not be tried: it makes the checkout sandbox-writable (see [Working directories](#working-directories-under-the-read-outside-working-directories-block)).
   Turning the setting off does not unsandbox anything: sandboxed Bash still reads only what `sandbox.filesystem` allows, and the agent's `Read` tool keeps its `permissions.deny` rules on credential paths.
4. `permissions.deny` carries all the tamper-protection rules:
   - `Edit(~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**)` — the operation catalogue;
   - `Edit(~/.claude/magpie/**)` — the fixed path the rules name;
   - `Edit(.apache-magpie-overrides/tools/vetted-ops/**)` — the policy;
   - `Edit(//**/.apache-magpie-overrides/tools/vetted-ops/**)` — the same path under any directory, since discovery starts from the working directory;
   - `Edit(~/.config/apache-magpie/vetted-ops/**)` — the approved policies, the only ones the dispatchers act on;
   - `Edit(//**/.git/**/apache-magpie/tools/vetted-ops/**)`, `Edit(//**/.svn/apache-magpie/tools/vetted-ops/**)` and `Edit(//**/.apache-magpie-local/tools/vetted-ops/**)` — the same policy kept in a maintainer's personal layer, for a project that has not adopted Magpie.

   They are what makes an unprompted read safe to allow: the `allow` rests on the catalogue's shape, so the agent that calls the dispatcher must not be able to edit it.
   A missing rule is a must-fix.
5. `sandbox.excludedCommands` keeps the `vetted-op-read`, `vetted-op-tracker`, `vetted-op-tracker-batch`, `vetted-op-tracker-batch-unprompted`, `vetted-op-git`, `vetted-op-cloud` and `vetted-op` exclusions, one launcher entry each with the literal `~`, as in [the framework's own settings](#the-frameworks-own-claudesettingsjson).
   Without them, an allowed call runs inside the sandbox, where its `gh` cannot verify TLS: a silent failure again.
   Exclusions left over for the older `uv run --project ~/.claude/magpie/vetted-ops …` and `uvx --from ~/.claude/magpie/vetted-ops …` forms match no call any more and can go.
6. The agent-guard plugin is installed, so the `vetted-ops-spelling` guard turns an expanded spelling into a refusal instead of a sandboxed call that fails silently.
7. The protected uv cache `~/.local/share/apache-magpie/vetted-ops/uv-cache/current` exists and the operator can write it.
   The launcher sets `UV_CACHE_DIR` to it, never falls back to the sandbox-writable `~/.cache/uv`, and refuses to run while it is missing, naming the `mkdir -p` that creates it.
   The magpie-vetted-ops plugin's `SessionStart` hook creates it: one directory per plugin version under `uv-cache/`, with `current` linked to the newest.
   The sandbox cannot write under `~/.local/share/apache-magpie/`, so when the hook has not run yet, start a new session or run that `mkdir -p` in your own terminal.

```jsonc
// committed project .claude/settings.json, or user scope
"sandbox": {
  "excludedCommands": [
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *"
    // ...plus the vetted-op-tracker, vetted-op-tracker-batch, vetted-op-tracker-batch-unprompted, vetted-op-git, vetted-op-cloud and vetted-op launcher entries
  ]
},
"permissions": {
  "allow": [
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)"
  ],
  "deny": [
    "Edit(~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**)",
    "Edit(~/.claude/magpie/**)",
    "Edit(.apache-magpie-overrides/tools/vetted-ops/**)",
    "Edit(//**/.apache-magpie-overrides/tools/vetted-ops/**)",
    "Edit(~/.config/apache-magpie/vetted-ops/**)",
    "Edit(//**/.git/**/apache-magpie/tools/vetted-ops/**)",
    "Edit(//**/.svn/apache-magpie/tools/vetted-ops/**)",
    "Edit(//**/.apache-magpie-local/tools/vetted-ops/**)"
  ]
  // and: no ask rule matching vetted-op-read,
  // no "blockReadsOutsideWorkingDirectories": true in any scope
}
```

An agent definition that narrows its tools, such as a read-only gatherer's `tools:` list, names the same `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *` form; any other spelling is a prompt the agent cannot answer.

The imperative covers the read dispatcher only.
`vetted-op-tracker` and `vetted-op` write: they keep their `ask` rule and never go in `allow` ([why](#the-frameworks-own-claudesettingsjson)), so a skill runs them from the foreground session, never from a background agent.

### The read-only gatherer agent

Unprompted reads are safe in a background agent only if that agent cannot act on what it reads.
A general-purpose agent can: it has `Bash`, `Edit` and `Write`, and it reads private mail and tracker text written by outsiders, any of which may carry a prompt injection.
For Claude Code the framework ships a narrower agent,
[`tools/agent-isolation/agents/magpie-gatherer.md`](../../tools/agent-isolation/agents/magpie-gatherer.md).
`pr-management-stack-review`'s layer readers and the `security-issue-sync` and `security-issue-triage` bulk-mode subagents dispatch it where it is installed,
and fall back to `general-purpose` where it is not.
For the security skills the orchestrator reads the mail and runs the local-clone checks first, and inlines the results, since the agent has no mail tool.
`pr-management-code-review` prefetch instead uses
[`magpie-gatherer-offline`](../../tools/agent-isolation/agents/magpie-gatherer-offline.md),
whose only tools are `Read`, `Grep` and `Glob`; it has no hooks and cannot make dispatcher or other remote calls.
If that local-read-only grant is unavailable, the parent assesses the saved reads with prefetch disabled.
Install Step V.2, verify check 21 and the update inventory cover both user-scope files.
The remote-read agent, `magpie-gatherer`:

- **Tools:** `Read`, `Grep`, `Glob` and `Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)`; no MCP tool, nothing that writes.
  It runs on the session's model.
- **Its own hook enforces the Bash limit:** the `tools:` line is not trusted alone, so a `PreToolUse` hook in the agent's frontmatter denies every Bash command except that exact read, with no chaining, redirection, `--config` or `--policy-from` (another policy), each parameter a plain word or one quoted phrase.
  It allows `--save`, which `vetted-op-read` writes only into the policy workspace's `saved/` directory, and only once that directory exists and holds its `.vetted-ops-save` marker.
  It fails closed: if the guard itself cannot run (no `python3`, unreadable input), it exits 2, the one exit code Claude Code treats as a block; any other failure would let the command through.
  `vetted-op-read` itself refuses every forge or tracker write before it reads the policy.
- **No mail reads:** a list-wide search such as PonyMail's `search_list` stays behind the harness prompt ([`family-mcp-allows.json`](../../plugins/magpie-setup/skills/setup/setup_preflight/family-mcp-allows.json)), which a background agent cannot answer, and the skills that use the agent read PRs, not mail.
- **User scope, not a plugin:** Claude Code ignores a plugin agent's `hooks`, `mcpServers` and `permissionMode`, and a plugin-wide hook would have to match the agent's name, which any agent can take.
  So install Step V.2 copies it to `~/.claude/agents/` and proposes `Edit(~/.claude/agents/**)` in the user-scope deny list, since the hook runs outside the sandbox; verify check 21 checks the tools, the hook and that deny rule; update reports drift from the framework's copy.

The agent returns a report; the orchestrator applies every change, sequentially, after the operator confirms it.

## Host-only uv state

Several things run Python through uv **outside** the sandbox: the excluded `~/.claude/magpie/vetted-ops/launcher/vetted-op …` and `uvx --from ~/.claude/magpie/…` commands (`vetted-op-read` among them, with no prompt at all), MCP servers launched with `uv`, hooks that call `python3`, and every `uv` / `prek` you run from a terminal.
Whatever they execute must live where a sandboxed command cannot write, or any sandboxed command — which runs without a prompt — can plant code that runs unsandboxed the next time one of them starts.
Two places used to break that rule:

- **`~/.local/share/uv/`** holds uv's managed interpreters (often what `python3` on `PATH` resolves to), its tool venvs (`prek`, `ruff`) and its credentials store.
  It stays in `allowRead`, so sandboxed uv can still use the interpreters already installed, but it is never in `allowWrite`.
  Its `credentials/` directory is in `denyRead`: a package index that needs a login from `uv auth login` works from a terminal, not in the sandbox.
  The cost: a sandboxed `uv python install` or `uv tool install` fails; run those from a terminal.
  That includes the Python 3.14 the framework runs on, and its launcher: run `uv python install 3.14` and install `magpie-python` (`plugins/magpie-setup/launcher/magpie-python`) to `~/.local/bin` once from a terminal; `/magpie-setup:upgrade` prints both commands.
  The launcher is copied from somewhere the sandbox cannot write, since every hook runs it outside the sandbox: a marketplace plugin directory as it is, while a pinned snapshot or a framework checkout, both inside the sandbox-writable project, is checked first against `apache/magpie` at its pinned tag (or `main`) and installed only when the two match.
  Every Magpie tool, skill step and hook starts Python through `magpie-python`, which runs that installed interpreter in place: never one from the working directory's `.venv` or uv config, and never anything from uv's cache, which the sandbox can write.
  A `-m` or `-c` start also gets `-P`, so a package planted under the same name in the working directory, for a skill someone else's repository, is never imported ahead of Magpie's own.
  It also skips any interpreter, and refuses a `uv`, whose real path lies where a sandboxed agent can write (the launch directory and the directories above it, temporary directories, `~/.cache`), the same rule as `agent-iso.sh`'s trusted `python3`: a `python3.14` planted early on `PATH` is passed over, and when it is the only one, the launcher stops and asks for `uv python install 3.14`.
- **`~/.cache/uv/`** is the cache `uvx` runs from: `uvx --from <path> <cmd>` executes the unpacked package straight out of `archive-v0/`.
  Sandboxed uv needs a writable cache, and Claude Code has no environment that applies only inside the sandbox, so the split goes through a file the sandbox cannot read.
  The launchers of vetted-ops, adversarial-review and `cve-tool` do not depend on that split: each sets `UV_CACHE_DIR` to its own protected cache, `~/.local/share/apache-magpie/<tool>/uv-cache/current`, and refuses to run without it.

The user-level uv config gives the host its own cache, and `Read(~/.config/uv/uv.toml)` hides it from the sandbox:

```toml
# ~/.config/uv/uv.toml — written by setup-isolated-setup-install (Step U).
# Host-only uv state. The sandbox is denied reading this file, so sandboxed uv
# keeps its default, sandbox-writable cache (~/.cache/uv); everything uv runs
# outside the sandbox uses a cache no sandboxed command can write.
# Absolute path: uv does not expand `~` here, and a relative path would land in
# the working directory.
cache-dir = "/home/<you>/.local/share/uv-host/cache"
```

uv silently skips a user config it cannot read, so the sandbox side needs nothing else.
Keep the host cache outside every directory a sandboxed command can write, in every project: each `allowWrite` and `additionalDirectories` entry, each project root, and the roots the sandbox writes without a grant (`/tmp`, `/private/tmp`, `/var/folders`, `$TMPDIR`). `~/.cache/` is granted to all projects, which is why it does not live there.
`Edit(~/.config/uv/**)` keeps the agent's own file tools off the config.

**After switching, reinstall what the host executes** from a terminal, since anything the sandbox could write before may already have been changed:

```bash
d="$(uv python dir)"
uv python install --reinstall $(uv python list --only-installed --output-format json \
  | jq -r --arg d "$d" '.[] | select(.path != null and (.path | startswith($d))) | .version' | sort -u)
uv tool upgrade --all --reinstall
```

The old `~/.cache/uv/` stays as the sandbox's cache; the host never reads it again.

**prek has the same problem.** The git hooks of a commit you make in a terminal run prek outside the sandbox, from hook environments under its home: `~/.cache/prek/` by default, which the `~/.cache/` grant makes sandbox-writable. Nothing excluded from the sandbox runs prek, so the settings `env` (which only Claude Code's own commands see, never your terminal) does the split: `"PREK_HOME": "~/.cache/prek-sandbox"` gives sandboxed prek a home of its own, and `Edit(~/.cache/prek/**)` keeps sandboxed commands out of the terminal's. prek expands the `~`. The first sandboxed `prek run` after the switch rebuilds its hook environments there once. When the project uses prek (a prek config at its root, or an installed git hook that runs prek), `sandbox-lint` fails a settings file whose `PREK_HOME` is missing or overlaps `~/.cache/prek`; with no project to inspect, it assumes prek is in use. The same split applies to every hook manager with a home in the [hook-manager registry](../../tools/hook-manager/registry.json); see the [contract](../../tools/hook-manager/README.md#home).

The `env` also reaches a command Claude Code runs *outside* the sandbox (an approved bypass, often a signed commit). The whole-user [git-hook dispatcher](#whole-user-with-the-per-repo-dispatcher) covers that: a hook it runs with no `SANDBOX_RUNTIME` in the environment gets `PREK_HOME=~/.local/share/prek-host` and a host-only `XDG_CACHE_HOME` (for the pip, go, npm and uv caches the hooks use), whatever the env said. It only runs when git reaches it: a repository-level `core.hooksPath` (some `prek install` runs set one) overrides the global one and skips the dispatcher. magpie-setup's session-start hook removes one that points at the repository's own `.git/hooks` (redundant, since the dispatcher chains there anyway), relocates husky v9's exact `.husky/_` value after checking its dispatcher chain, and says so; any other value is reported, and `setup-isolated-setup-verify` flags it. With per-project scope there is no dispatcher, so do not bypass the sandbox for a commit there.

**pnpm gets a home of its own too, one per project.** pnpm keeps the pnpm versions it downloads and runs (`PNPM_HOME/.tools`), its metadata cache and its package store outside the project: under `~/Library/` on macOS, which the sandbox refuses, so a sandboxed `pnpm install` fails, and the cache under `~/.cache/pnpm/` on Linux, which the `~/.cache/` grant would hand to sandboxed commands while a host pnpm reads it. `Edit(~/.cache/pnpm/**)` keeps sandboxed commands out of the host cache in every project.

A project that uses pnpm gives sandboxed pnpm a home under `~/.local/share/pnpm-sandbox/<project>/`, named after the repository (lower-case letters, digits, `.`, `_` and `-`, e.g. `airflow`), in its own committed `.claude/settings.json`: `PNPM_HOME` set to that directory, `npm_config_cache_dir` to its `cache/` subdirectory, `npm_config_cache` (npm's own cache, which the commands pnpm hands to npm use instead of the sandbox-denied `~/.npm`) to its `npm-cache/` subdirectory, with the directory in `sandbox.filesystem.allowRead` and `allowWrite`. Create the directory once, outside the sandbox (`mkdir -p ~/.local/share/pnpm-sandbox/<project>`): a grant takes effect only on a directory that exists, and a sandboxed command cannot create it, since `~/.local/share` itself is not writable. The home holds pnpm's content store; the virtual store stays in the project (`node_modules/.pnpm`), linked from it (hard links on Linux), and the project's git hooks run that code outside the sandbox on a commit from a terminal. That is why the home is per project and outside `~/.cache/`: under the shared `~/.cache/` grant, a sandboxed session in *any* project could plant code that this project's hooks then run on the host. With a per-project grant, only this project's sessions can write its packages.

Do not move the virtual store out of the project, with pnpm's global virtual store (`npm_config_enable_global_virtual_store`) or otherwise. TypeScript resolves a package's types by walking up from the package's real path to the project's `node_modules`, where the project's own `@types/*` packages are linked; from a virtual store anywhere else that walk never reaches them, types collapse to `any`, and type-aware checks fail (an Airflow UI went from 0 to 148 `tsc` errors), while autofixes can rewrite correct code. The cost of keeping it in the project: Claude Code refuses to create `.idea/codeStyles` inside the project tree, so a sandboxed install fails on a package that ships one (`iconv-lite` 0.6.3 does; 0.7.0 and later do not). Such a project overrides that package to a release without it (a pnpm `overrides` entry, `"iconv-lite": "^0.7.0"`). Do not run the install outside the sandbox instead: it runs every dependency's install scripts with your own permissions, the step this setup keeps in the sandbox. A package with no such release is a gap to report (`setup-upstream-fix`); see [the troubleshooting entry](sandbox-troubleshooting.md#pnpm-install-fails-with-eperm-inside-the-sandbox). No project's settings may grant `~/.local/share/pnpm-sandbox/` itself, whether or not it uses pnpm, and none may move pnpm's store or state directory (`npm_config_store_dir`, `npm_config_state_dir`, `npm_config_virtual_store_dir`) out of the home.

Spell the home exactly `~/.local/share/pnpm-sandbox/<project>` (or its absolute form), and the cache exactly that plus `/cache`: pnpm expands no other form, and turns `${HOME}/...` into a directory inside the project, and the dispatcher recognises the home only by that literal prefix, so a spelling such as `~/.local/share/./pnpm-sandbox/...` would slip past it. The framework's shared settings leave all of this out, since npm reads the same `npm_config_*` names and warns about each on every command. When the project uses pnpm (a tracked `pnpm-lock.yaml` or `pnpm-workspace.yaml`, or an installed git hook that runs pnpm), `sandbox-lint` fails a settings file whose home is missing, spelled otherwise or not granted; for every project it fails a grant over the whole `~/.local/share/pnpm-sandbox/` and a moved store or state directory. Two projects share a home only if someone names them alike, which the lint cannot see across projects. Outside the sandbox, the dispatcher drops any pnpm directory pointing into `~/.local/share/pnpm-sandbox/` (and a global-virtual-store flag set beside it), so a hook's own pnpm uses the host defaults instead of a pnpm binary sandboxed commands downloaded.

Projects set up before the switch may still carry the old write grant. `sandbox-add-project-root.sh` removes it whenever it runs (on checkout, adopt and upgrade), and magpie-setup's session-start hook removes it from the checkout's `.claude/settings.local.json` the next time a session opens there, and says so. A linked worktree's main checkout is cleaned when a session opens in it: the worktree's `.git` file is sandbox-writable, so the hook never follows it. A broader grant, or one in user-scope or committed settings, is reported for you to remove; those files are yours.
`sandbox-lint` fails a settings file that makes `~/.local/share/uv` writable or lacks the two `~/.config/uv` deny rules; `setup-isolated-setup-verify` checks the config file itself.

## Project-root coverage in the sandbox allowlists

The `.` entry in `sandbox.filesystem.allowRead` is **intended** to
mean "the session's current working directory, resolved at
access-time" — exactly the same semantics `allowWrite: ["."]` has.
In practice the two sides diverge in the harness: `allowWrite`
keeps `.` literal (resolved per access), while `allowRead`
pre-resolves the path list at session start to absolute paths *and
silently drops the literal `.`*. The consequence is that a session
in a freshly-cloned adopter repo can **write** to CWD but cannot
**read** from it under the sandbox — `git rev-parse --git-dir`
fails with `Operation not permitted`, and `Read`-tool reads of
files like `.apache-magpie.lock` fail too. The full reproducer
and harness-side analysis is in
[issue #197](https://github.com/apache/magpie/issues/197).

The framework's defensive fix is to add the project root as an
**explicit absolute path** to both `sandbox.filesystem.allowRead`
and `sandbox.filesystem.allowWrite` in the adopter's **project-local**
settings file — `<repo>/.claude/settings.local.json`. The `.`
entry stays in the committed project-scope `settings.json` — the
explicit absolute path in `settings.local.json` is belt-and-braces:

- If the harness ever stops resolving `.` consistently, the
  explicit absolute path still covers the project.
- If `.` works correctly, the explicit entry is redundant but
  harmless.

### Why project-local, not user-scope and not committed-project

Three scopes the harness merges, top to bottom:

| Scope | File | Shared by | Suitable for the fix? |
|---|---|---|---|
| User | `~/.claude/settings.json` | every session on the host (every adopter project, every tool) | **No** — pollutes user-scope with every adopter project's abs path. |
| Project (committed) | `<repo>/.claude/settings.json` | every contributor on the project | **No** — machine-specific abs paths would leak into the repo. |
| Project (local, gitignored) | `<repo>/.claude/settings.local.json` | this machine, this checkout only | **Yes** — per-machine, per-project, never committed. |

Worktrees handle themselves: each worktree has its own working
tree (and so its own `.claude/` directory and its own
`.claude/settings.local.json`). The helper writes each worktree's
absolute path into **that worktree's own** settings.local.json,
not into a shared file. When a session starts in worktree A, the
harness reads worktree A's settings.local.json and sees the
explicit allow for worktree A's root — nothing more.

The committed project-scope `settings.json` is **never** modified
by the helper; the user-scope `settings.json` and
`settings.local.json` are likewise never touched.

### Security rationale — why project-local is safe to write to

A reasonable question: *"the helper writes a config file that
governs the sandbox itself. If the sandbox grants write access to
the project tree, can a compromised agent rewrite that file and
broaden the sandbox for the next session?"* The answer is no, but
only because the protection comes from **Claude Code's built-in
sandbox denylist**, not from anything the framework can configure.
Walking the threat model:

**1. Bash writes from inside the sandbox: blocked by the harness.**
Claude Code's sandbox resolves the user's
`sandbox.filesystem.allowWrite` against a hardcoded
`denyWithinAllow` set that always includes
`<repo>/.claude/settings.json`,
`<repo>/.claude/settings.local.json`,
`<repo>/.claude/skills/`, and the user-scope settings files. This
is enforced at the bubblewrap (Linux) / Seatbelt (macOS) syscall
level — the write fails with `Operation not permitted` regardless
of what `allowWrite` says. Verify empirically with a single line:

```bash
echo "test" >> .claude/settings.local.json
# zsh: operation not permitted: .claude/settings.local.json
```

There is no settings.json field that overrides this protection
(no `denyWrite` user-config exists at the time of writing); the
harness owns it. So a sandboxed Bash invocation, even one running
attacker-chosen code, cannot mutate `.claude/settings.local.json`
to broaden the next session's sandbox.

**2. The agent's file-editing tools bypass the sandbox.**
Edit, Write and NotebookEdit call into the harness directly, not
through a Bash subprocess, so the sandbox's `denyWithinAllow` does
not apply. The framework closes the bypass by adding path denies in
the committed `.claude/settings.json`:

```jsonc
"deny": [
  "Edit(.claude/settings.json)",
  "Edit(.claude/settings.local.json)"
]
```

Two rules, not six. In `permissions`, `Edit(path)` is *the* path
rule for file writes and covers every file-editing tool; a
`Write(path)` or `NotebookEdit(path)` rule is not matched by the
file permission check, so listing one alongside protects nothing and
misleads the next reader into thinking the surface is covered twice.
(Bare tool names — `"Write"` — and `Tool(param:value)` deny / ask
rules still use each tool's own name.)

A compromised agent that tries `Edit('.claude/settings.local.json', ...)`
hits the deny rule and the call fails. The denies are committed at
project scope, so every contributor inherits them; an adopter who
follows the framework's settings template gets them automatically.

**3. The framework's own helper also gets blocked from inside the sandbox.**
The same `denyWithinAllow` that defends against attack also blocks
[`sandbox-add-project-root.sh`](../../tools/agent-isolation/sandbox-add-project-root.sh)
when it is invoked through the agent's `Bash` tool from inside a
sandboxed session. Three legitimate-write paths remain, all
auditable:

- **User-terminal post-checkout hook.** `git worktree add` /
  `git checkout` fired from the operator's shell triggers
  `post-checkout`, which runs the helper in the *shell's* context —
  outside the agent sandbox. Writes succeed normally.
- **First-time install.** `setup-isolated-setup-install` is
  typically run with the operator's awareness; its Step P
  invocation of the helper happens in a context where the operator
  is already approving setup actions.
- **`dangerouslyDisableSandbox: true` from agent sessions.**
  `/magpie-setup:setup install`, `update`, and `worktree-init` invoke the
  helper with explicit sandbox bypass. Every bypass triggers
  [`sandbox-bypass-warn.sh`](../../tools/agent-isolation/sandbox-bypass-warn.sh)'s
  bold-red banner naming the command, the reason, and the file
  being touched; the operator approves per call. No silent writes.

**4. No vector via commits.**
`<repo>/.claude/settings.local.json` is gitignored — the adopt
flow adds the line to `.gitignore`, and
[`/magpie-setup:setup verify`](../../plugins/magpie-setup/skills/setup/verify.md)
Check 4 surfaces ✗ if it is missing. The helper itself runs
`git check-ignore` against the target file before writing and
*refuses* to write when the file is not ignored (defense in depth
against a stale `.gitignore`). A malicious contributor cannot ship
sandbox-allowlist content via a PR.

**5. No vector via the helper's inputs.**
The helper takes paths exclusively from
`git rev-parse --show-toplevel` and
`git worktree list --porcelain` — both walk the operator's own
local git state. A `.claude/settings.local.json` that is a symbolic
link is skipped with a warning. The only paths added are working directories the
operator has already created themselves with `git clone` /
`git worktree add`. No command-line path argument; no
environment-variable injection.

**6. Cross-project isolation, as a bonus.**
A session in project A reads
`<A>/.claude/settings.local.json` and gets read+write access only
to A. A session that `cd`s into project B mid-session keeps A's
settings (loaded at session start), so it sees A's grants — never
B's. The same fix at user-scope (`~/.claude/settings.json`) would
have given every Claude Code session on the host read+write access
to every adopter project the operator has ever set up; project-local
scope confines the grant.

**Net:** every write path to the file is either physically blocked
or requires explicit per-call user approval. The harness's built-in
sandbox protection is what makes this true — the framework cannot
configure it, but it can verify and document it.

### `sandbox-add-project-root.sh`

The framework ships
[`tools/agent-isolation/sandbox-add-project-root.sh`](../../tools/agent-isolation/sandbox-add-project-root.sh)
to perform this addition idempotently. Installed during
[`setup-isolated-setup-install`](../../plugins/magpie-setup/skills/isolated-setup-install/SKILL.md)
into `~/.claude/scripts/sandbox-add-project-root.sh` (the
*script file* lives user-scope so a single install covers every
adopter project on the host; what it *writes* is project-local).
The helper:

- Resolves `git rev-parse --show-toplevel` in the current working
  directory.
- With `--all-worktrees`, also enumerates
  `git worktree list --porcelain` and writes a separate entry
  into **each worktree's** own `.claude/settings.local.json`.
- Without the flag, writes only the current worktree's path
  into the current worktree's `.claude/settings.local.json`.
- With `--all-worktrees` run from a main checkout, also adds that
  checkout's `.apache-magpie-local/`, `.claude/settings.json` and
  `.claude/settings.local.json` to each linked worktree's `allowRead`
  only, never to `allowWrite`: the worktree inherits that personal layer
  and loads those settings first, so the skills must be able to read
  them. Only from there: a worktree's `.git` file is writable from inside
  the sandbox, so the main checkout is never derived from it, and
  without the flag nothing is added. A path that is a symlink, or does
  not exist yet, is not granted, and every run, with or without the flag,
  drops an inherited grant whose path has since become a symlink. Between
  runs, the setup pre-flight reports such a swap at the next skill start
  (`inherited-path-symlink`).
- Also adds the [working directory](#working-directories-under-the-read-outside-working-directories-block)
  `/tmp/claude-<uid>`, resolved, to `permissions.additionalDirectories`;
  `--no-working-dirs` skips it. It removes `$HOME/.claude/magpie` from
  that list where an earlier version added it, with or without the flag.
- Creates `.claude/settings.local.json` from scratch if missing
  (with only the `sandbox.filesystem` block and
  `permissions.additionalDirectories` — nothing else is touched).
- Updates the file in place, atomically (`jq` → tmp → `mv`).
- Skips any path already present in either array (idempotent).
- Tolerant of missing prerequisites (no `jq`, not in a git repo,
  invalid existing JSON) — warns on stderr and exits 0 so the
  calling hook is never derailed by a half-installed setup.

### When the helper runs

The helper is invoked from four points in the framework's lifecycle:

1. **At install** — `setup-isolated-setup-install` runs the
   helper with `--all-worktrees` against the adopter repo the
   operator is sitting in.
2. **During installation** — `/magpie-setup:setup install` Step 12 runs the
   helper with `--all-worktrees` so a fresh adopter repo with
   pre-existing worktrees has every working-tree path covered
   without an extra round-trip through
   `setup-isolated-setup-install`.
3. **During upgrade** — `/magpie-setup:setup update` Step 6c, after
   the per-worktree `worktree-init` chain, runs the helper with
   `--all-worktrees` so any worktree added since adopt has its
   path written into its own settings.local.json.
4. **Per worktree, on creation — where a `post-checkout` hook
   exists.** `git worktree add` fires `post-checkout` in the new
   working tree; the hook runs the helper *without*
   `--all-worktrees`, so the new worktree lands its own abs path
   in its own `.claude/settings.local.json` with no operator
   action.

   Two things install such a hook, and a host may have **neither**:
   `/magpie-setup install` writes a repo-local one **on the pinned
   snapshot install only** — the marketplace path writes no hook —
   and whole-user scope installs a global one covering every repo.
   With neither, this point does not fire, and a new worktree needs
   `/magpie-setup:setup worktree-init` to get its path written.

The verification surface:

- [`setup-isolated-setup-verify`](../../plugins/magpie-setup/skills/isolated-setup-verify/SKILL.md)
  Check 8 — live sandboxed read+write probe of the project root,
  plus the static cross-check that the abs path is in the current
  worktree's `.claude/settings.local.json`.
- [`/magpie-setup:setup verify`](../../plugins/magpie-setup/skills/setup/verify.md)
  Check 8b — static cross-check that the current worktree's
  abs path is in its own `.claude/settings.local.json`.

### Per-project vs whole-user scope

[`setup-isolated-setup-install`](../../plugins/magpie-setup/skills/isolated-setup-install/SKILL.md)
offers two scopes for the project-root sandbox-allowlist setup.
The operator picks one during install; both are reversible.

**Recommended default depends on host state.** The install skill
first checks whether whole-user (global) scope is already active
(`git config --global --get core.hooksPath` pointing at the shared
hook dir). When it is **not yet set up on the host**, the skill
proposes **whole-user (global) as the default** — it is the
recommended baseline that covers every current and future repo in
one pass. When global scope is **already active**, the skill
defaults to per-project for the specific repo being installed (the
global hook already covers the host). The operator can always pick
the other scope.

| Scope | What it covers | Mechanism | Reversal |
|---|---|---|---|
| **Per-project** | The single adopter repo the operator is sitting in when running the install skill. Each subsequent adopter project needs the install skill re-run there. | The helper runs once with `--all-worktrees` against the current repo; nothing global is touched. The per-repo `post-checkout` hook chains into the helper on future `git checkout` operations within that repo — but `/magpie-setup install` writes that hook **only on the pinned snapshot install**, so under a marketplace install a new worktree needs `/magpie-setup worktree-init` instead. | None needed — per-project scope is inert outside the configured repos. |
| **Whole-user (global)** (recommended default when not yet set up) | Every git repo on the operator's host, existing and future. Includes non-Magpie Claude-Code-aware projects (any project with a `.claude/` directory). | Walks the operator's existing checkouts under prompted root dirs and writes each one's `settings.local.json`; sets `git config --global core.hooksPath ~/.claude/git-hooks/` and installs the universal [`git-global-post-checkout.sh`](../../tools/agent-isolation/git-global-post-checkout.sh) there. | `git config --global --unset core.hooksPath` restores per-repo hook lookup. The populated `settings.local.json` files stay (they are harmless if the operator no longer wants them, and gitignored so they cause no commit noise). |

#### Important trade-off — `core.hooksPath` shadows per-repo hooks

When `core.hooksPath` is set globally, git looks up hooks **only**
in that directory for every repo on the host. Every per-repo
`<repo>/.git/hooks/*` becomes inert across the host. If the
operator has hooks they care about (pre-commit formatters,
commit-msg linters, pre-push gates, project-specific
post-checkout actions), those will no longer fire after whole-user
scope is set, unless the operator migrates them into
`~/.claude/git-hooks/`.

The *simple* whole-user flavour installs **only** the
`post-checkout` hook in the shared dir, so pre-commit / commit-msg
/ pre-push / other hook types would need their own files there to
fire. The **dispatcher flavour** removes that cost entirely — it
chains the shared hooks back to each repo's own `.git/hooks/`, so
per-repo hooks keep working with no migration. See
[Whole-user with the per-repo dispatcher](#whole-user-with-the-per-repo-dispatcher).
Pick simple only if you run no per-repo hooks and want the minimal
footprint.

The install skill surfaces this trade-off loudly before setting
`core.hooksPath` and requires explicit operator acknowledgement.
See
[`setup-isolated-setup-install` Step P.0a](../../plugins/magpie-setup/skills/isolated-setup-install/step-p-sandbox-allowlists.md#step-p0a--loud-disclosure-before-setting-whole-user-scope).

#### When to pick which scope

- **Pick per-project** when:
  - You adopt one or two projects on this host and prefer not to
    touch global git config.
  - You have per-repo hooks (pre-commit, commit-msg, etc.) you
    rely on and do not want shadowed.
  - You are evaluating Magpie and have not yet decided
    whether to commit to the framework.

- **Pick whole-user** when:
  - You adopt many Claude-Code-aware projects and do not want to
    re-run the install skill in each.
  - You add worktrees frequently and want each one's
    `settings.local.json` auto-populated without per-worktree
    action.
  - You do not rely on per-repo hooks (or are prepared to migrate
    them into the shared dir).
  - You sync `~/.claude/` across machines via the private dotfile
    repo (the global config + hook propagates with the sync).

Switching scopes later is non-destructive: the install skill is
idempotent. Re-running it with a different scope is the supported
upgrade path. The walking pass under whole-user scope is also a
one-time bulk operation — once existing checkouts are populated,
the global `post-checkout` keeps everything aligned going forward.

#### The sandbox has to read the shared hook dir

Global `core.hooksPath` points git at `~/.claude/git-hooks/`, under
the home directory the sandbox read-denies. Git run inside the
sandbox then sees no hook directory at all and skips every hook
without an error — `pre-commit` (and so `prek`), `commit-msg`,
`pre-push` alike — so an agent's sandboxed commit goes out
unchecked and CI is the first to notice. Grant the directory
read-only in user-scope settings, where the scope lives too:

```jsonc
// ~/.claude/settings.json
"sandbox": {
  "filesystem": {
    "allowRead": [
      "~/.claude/git-hooks/"
      // and "~/.claude-config/git-hooks/" when the hooks are
      // symlinks into the sync repo: the sandbox checks the
      // resolved path
    ]
  }
}
```

The install skill proposes it at Step P.3-whole-user, and
`setup-isolated-setup-verify` check 8 flags it when missing.

#### Whole-user with the per-repo dispatcher

The `core.hooksPath`-shadowing trade-off above has a clean
resolution: instead of a plain `post-checkout` in the shared dir,
install the **dispatcher**
([`tools/agent-isolation/git-hook-dispatcher.sh`](../../tools/agent-isolation/git-hook-dispatcher.sh))
under *every* hook name. Each dispatcher runs the framework's own
logic for that hook type (the `post-checkout` sandbox-allowlist
sync) **and then chains through to the repo-local
`.git/hooks/<name>`** — so your per-repo hooks keep firing even
though `core.hooksPath` is global. This is the **recommended
whole-user flavour** for anyone who uses prek, pre-commit, husky,
lefthook, or any per-repo hook.

The dispatcher is basename-keyed (one script, symlinked to each
hook name), resolves the local hook via `git rev-parse
--git-common-dir` (worktree-safe), and `exec`s it with the
original argv + inherited stdin, so a failing local `pre-commit` /
`pre-push` still aborts the git operation. A repo with **no** local
hook is a clean no-op.

At session start, magpie-setup moves husky v9's exact repository value `core.hooksPath=.husky/_` to `magpie.localHooksPath` after verifying the installed dispatcher, wrapper directory and hook-name symlinks; the dispatcher then chains to that worktree's `.husky/_/<name>` wrapper.

**The hook-manager PATH shim.** prek, overcommit and CaptainHook honour
`core.hooksPath`, so a bare install under whole-user scope would write its
hook into the *shared* dir, not the repo. The framework ships a transparent
shim
([`tools/agent-isolation/hook-manager-shim.sh`](../../tools/agent-isolation/hook-manager-shim.sh),
installed as `~/.claude/bin/<tool>` with `~/.claude/bin` prepended to
PATH) that rewrites **only** the install action — for prek, injecting
`--git-dir "$(git rev-parse --git-common-dir)"`; for overcommit and
CaptainHook, setting `core.hooksPath` to `<absolute common dir>/hooks` —
so the hook lands in the repo-local `.git/hooks/` where the dispatcher
finds it.
CaptainHook's Symfony Console CLI also accepts the command after global
options (`captainhook -n install`) or as an abbreviation (`captainhook
inst`), so the shim matches the action at any non-option argument that
prefixes it.
Every other command passes straight through, and the shim is
a no-op on hosts with no global `core.hooksPath`.
Composer keeps CaptainHook in `vendor/bin`, which is not on `PATH`, so
when the shim finds no real binary there it runs
`<repository root>/vendor/bin/captainhook`; a global binary on `PATH` wins
over the project's pinned one, and a `vendor/bin` symlink back to the shim
is refused instead of exec'd.
CaptainHook's `captainhook/hook-installer` and `captainhook/plugin-composer`
Composer plugins still run outside the shim, so its install is one explicit
`~/.claude/bin/captainhook install` with `extra.captainhook.disable-plugin`
set to `true` in `composer.json`; an install through the shim warns when a
plugin is enabled.
When the dispatcher chains into an overcommit hook, it exports the same
`core.hooksPath` override so overcommit's run-time self-check accepts the
hook instead of looking for its hook in the shared dir.
lefthook refuses to install at all while a global `core.hooksPath` is set, so the same shim installed as `~/.claude/bin/lefthook` runs `lefthook install` with `GIT_CONFIG_GLOBAL=/dev/null` whenever the global config holds one, and lefthook then resolves its own target to the common dir.
`lefthook install --force` and `--reset-hooks-path` would still get that override through the shim (they cannot reach the shared dir or unset the setup), and the agent-guard `lefthook-hooks-path` guard blocks an agent from trying.
The shim covers the CLI only: an npm `postinstall` runs `node_modules/.bin/lefthook`, ahead of `~/.claude/bin` on PATH.
The shim, the host-only homes and the sandbox-lint checks all follow the
[hook-manager contract](../../tools/hook-manager/README.md):
one script serves every adapter in its registry, keyed by the name it is
installed under, and other hook managers (pre-commit, husky, …)
join by adding an adapter there.

Validated behaviour under this flavour (`core.hooksPath` global +
dispatchers + hook-manager shim):

| Repo's local hook | Result |
|---|---|
| prek shim in `.git/hooks/` (installed via the shim) | dispatcher → prek runs that repo's `.pre-commit-config.yaml` |
| overcommit hook in `.git/hooks/` (installed via the shim) | dispatcher → overcommit runs that repo's `.overcommit.yml`; its self-check sees the repo's hooks path |
| CaptainHook hook in `.git/hooks/` (installed via the shim) | dispatcher → CaptainHook runs that repo's `captainhook.json`; the shared dir keeps its dispatcher symlinks |
| husky v9 with saved `.husky/_` | dispatcher → that worktree's `.husky/_/<name>` wrapper → `.husky/<name>`; a non-zero hook aborts git except `post-checkout`, whose failure the dispatcher ignores as for other local hooks |
| local hook installed by a manager requiring no install fix (`simple-git-hooks`, `cargo-husky`, `git-code-format-maven-plugin`, `git-build-hook`) | dispatcher → local hook runs natively (installs straight to `.git/hooks/` ignoring global `core.hooksPath`) |
| hand-written `.git/hooks/<name>`, or one a manager without an adapter put there | dispatcher → that hook runs (heterogeneous tooling coexists) |
| none | dispatcher no-op; git operation proceeds cleanly |
| local hook exits non-zero | exit code propagates and the git operation aborts, except `post-checkout`, whose failure the dispatcher ignores |
| `post-checkout` | framework sandbox sync **and** repo-local `post-checkout` both run |

Managers using the `none` install strategy (`tools/hook-manager/README.md`) require no binary PATH shim because their installers already target the repository-local `.git/hooks/` directory directly regardless of global `core.hooksPath`:
- **`simple-git-hooks` (JavaScript):**
  Verified under whole-user dispatcher (v2.14.0).
  Installs directly into `$(git rev-parse --git-common-dir)/hooks/`.
  Commits in main checkout and linked worktrees chain to the local hook cleanly.
- **`cargo-husky` (Rust):**
  Verified under whole-user dispatcher (v1.5.0).
  Installs into `.git/hooks/pre-push`.
  Commits and pushes chain through dispatcher.
  In linked worktrees, `build.rs` searches for a `.git` directory and skips hook installation with a warning (`Warning: .git directory was not found`).
- **`git-code-format-maven-plugin` (Java):**
  From upstream source; not yet run under the whole-user dispatcher.
  Installs into `$(git rev-parse --git-common-dir)/hooks/` via JGit (`com.cosium.code:git-code-format-maven-plugin` 5.3).
  Commits in main checkout and linked worktrees chain through dispatcher cleanly.
- **`git-build-hook` (Java):**
  From upstream source; not yet run under the whole-user dispatcher.
  Installs into `.git/hooks/` via JGit (`getGitDir()`, v3.6.0).
  Commits in main checkout chain through dispatcher.
  In linked worktrees, JGit resolves `<commondir>/worktrees/<name>/hooks/`, which C-git ignores on commit.
  Note: running `mvn git-build-hook:configure` can write a repository-local `core.hooksPath`, which overrides Magpie's whole-user dispatcher.

Reversal is the same as simple whole-user (`git config --global
--unset core.hooksPath`), plus removing `~/.claude/bin` from PATH to
restore the stock manager binaries.

## Working directories under the read-outside-working-directories block

Where the vetted-ops dispatcher is used, this setting **must be off**: with
it on, every `vetted-op-read` call prompts, and the entries below do not
help, because the read check cannot resolve the literal `~` the commands
spell. See [Read-only vetted ops never prompt](#read-only-vetted-ops-never-prompt).
The rest of this section applies only where the setting is on anyway, for
instance forced by managed settings; such a machine cannot meet the
imperative and must not run bulk skills that fan out into background
gatherer agents.

Claude Code's `permissions.blockReadsOutsideWorkingDirectories` setting,
when it is on in user or managed settings, makes any read of a path
outside the session's working directories ask first. That covers the
agent's `Read` tool and Bash commands that name such a path. The
skills read the session scratch root on every run, outside the adopter
repository:

- **`/tmp/claude-<uid>`** — the session scratch root the sandbox makes
  writable, where skills keep temporary clones, rendered bodies and
  other intermediate files.

Without it, each such read prompts, and a bulk sync that fans out into
read-only gatherer agents turns into one prompt per read per agent.
Add it to `permissions.additionalDirectories` in the **project-local**
`<repo>/.claude/settings.local.json` — the per-host file the
[project-root coverage](#project-root-coverage-in-the-sandbox-allowlists)
fix already uses. [`sandbox-add-project-root.sh`](#sandbox-add-project-rootsh)
writes it there, next to the project root and the dev-tool paths:

```jsonc
"permissions": {
  "additionalDirectories": [
    "/tmp/claude-1000"              // "/tmp/claude-$(id -u)", resolved
  ]
}
```

Three rules for the entries:

- **Literal absolute paths.** The helper resolves `id -u`.
  A glob such as `/tmp/claude-*` is accepted and even listed as a
  working directory, but it is not matched: reads under
  `/tmp/claude-<uid>/…` keep prompting.
- **Per host, so project-local.** The path names this machine's uid.
  Keep it out of the committed project settings, and out of a
  user-scope `~/.claude/settings.json` that is
  [synced across machines](#syncing-user-scope-config-across-machines):
  a synced file carries one machine's paths to every other.
- **Never `~/.claude/magpie`.** The sandbox makes every working
  directory writable to sandboxed Bash, whatever `allowWrite` says; the
  `Edit(~/.claude/magpie/**)` deny binds only the file-editing tools.
  The vetted-ops commands run from that checkout outside the sandbox, so
  listing it would let sandboxed code change what runs outside. The
  helper removes the entry where an earlier version added it, and
  [sandbox-lint](../../tools/sandbox-lint/README.md) fails on any working
  directory that covers the checkout. Reads of the vetted-ops tree keep
  prompting while the read block is on, which is one more reason the
  block has to be off where the dispatcher is used.

For a single session, `/add-dir <path>` does the same without a settings
change, and the same rule applies. One case these entries do not cover: a Bash command that spells
the path with a literal `~` still prompts, because the read check does
not resolve `~` inside a command. Every vetted-ops command is spelled that
way, which is why the read block itself has to be off. `setup-isolated-setup-install` runs the
helper, `setup-isolated-setup-verify` checks the entries, and
`setup-isolated-setup-update` reports them when they are missing or
when `~/.claude/magpie` is listed.

## The clean-env wrapper

Layer 0 — strip credential-shaped env vars from the parent shell
before invoking `claude` — is implemented by
[`tools/agent-isolation/agent-iso.sh`](../../tools/agent-isolation/agent-iso.sh).

To make `claude-iso` available on your shell, install one global copy of
the script and source that. Your shell rc file sources the script outside every
sandbox, at each login, so the copy it reads must be one no agent can
change: a framework checkout, a pinned snapshot inside your tracker repo
and `~/.cache/apache-magpie/framework/` are all writable to the agents
you run there. The global copy sits in `~/.config/apache-magpie/`,
outside every workspace. Claude Code's sandboxed commands cannot write
it, and the `Edit(~/.config/apache-magpie/**)` deny rule keeps it out
of Claude Code's file tools. That rule is Claude Code's own: Codex,
Goose and Antigravity keep their writes inside the
workspace with their own sandboxes, OpenCode and Kiro rely on a sandbox the
adopter runs around the whole agent (for Kiro, see the
[clean-environment wrapper](../adapters/harnesses/kiro.md#clean-environment-wrapper)),
while Pi asks before a native write
outside the working folder, and Cursor, Copilot and Aider rely on their
per-write approval prompt, so never approve a write to that folder
there. Install it once, from the installed `magpie-security-tools` plugin
(`~/.claude/magpie/security-tools/agent-isolation/agent-iso.sh`), or from a
framework checkout through `verified-copy.sh`, which
refuses a modified, untracked or ignored copy and one that differs from
freshly fetched upstream `main`. An agent runs only the plugin's copy of that
helper (`~/.claude/magpie/security-tools/agent-isolation/verified-copy.sh`),
which the sandbox cannot write; the checkout's own
`tools/agent-isolation/verified-copy.sh` is for you to run in your own terminal
([where a copy is installed from](../../plugins/magpie-setup/skills/isolated-setup-update/script-inventory.md#where-a-copy-is-installed-from)).

The copy is taken from a directory that holds the framework's `tools/agent-isolation/`:
a framework checkout, a pinned snapshot (`<your-tracker>/.apache-magpie/`),
or a harness plugin that stages the whole repository (Antigravity, Goose, Pi).
Never take it from `~/.cache/apache-magpie/framework/current`, which the sandbox can write.
The [`setup-isolated-setup-install`](../../plugins/magpie-setup/skills/isolated-setup-install/SKILL.md) skill asks for that checkout too.

Copy the script into `~/.config/apache-magpie/` and source it from
there, never from a checkout, a snapshot or a cache, so that only you
change the file your login shell reads. The copy survives
branch / worktree / repo-path changes, travels with the rest of
`~/.claude/` when you sync dotfiles between machines, and works
regardless of whether the framework repo happens to be checked
out on a given host.

```bash
# one-time install (re-run to pick up an upstream wrapper change)
mkdir -p ~/.config/apache-magpie
install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/agent-iso.sh \
    ~/.config/apache-magpie/agent-iso.sh
# or, without the plugin, from the root of a framework checkout:
#   tools/agent-isolation/verified-copy.sh . tools/agent-isolation/agent-iso.sh \
#       ~/.config/apache-magpie/agent-iso.sh

# ~/.bashrc or ~/.zshrc — guarded so it's a no-op until the file exists
[ -f "$HOME/.config/apache-magpie/agent-iso.sh" ] \
    && . "$HOME/.config/apache-magpie/agent-iso.sh"
```

Trade-off: the copy is decoupled from the framework's own.
If a future framework release changes the wrapper (new passthrough vars, security fix), you need to
re-`cp` it into `~/.config/apache-magpie/` by hand. Diff the
two paths periodically — or schedule it via `/schedule` — to
surface drift.

All harnesses are isolated by default. To leave selected normal
commands unwrapped, set exclusions before sourcing the script:

```bash
export AGENT_ISO_EXCLUDE=claude,codex
# Or use one explicit opt-out variable:
export AGENT_ISO_DISABLE_CLAUDE=1
source "$HOME/.config/apache-magpie/agent-iso.sh"
```

Exclusions affect only the normal-command aliases; explicit
`claude-iso`, `codex-iso`, or `agent-iso <harness>` invocations remain
available.

Then use `claude-iso` instead of `claude` whenever you start a
session in the tracker repo:

```bash
cd ~/code/<tracker>
claude-iso
```

The wrapper hard-allows only a tiny passthrough list (`HOME`, `PATH`,
`SHELL`, `TERM`, `LANG`, `XDG_*`, `DISPLAY`, `SSH_AUTH_SOCK`,
`USER`, `LOGNAME`, `PWD`); everything else from the parent shell is
dropped via `env -i`.

**Optional — make the isolated wrapper your default `claude`.** Once
the wrapper is sourced, you can alias `claude` to it so every plain
`claude` invocation goes through the clean-env path:

```bash
# in your ~/.bashrc or ~/.zshrc, *after* the source line above
alias claude='claude-iso'
```

The wrapper looks for the underlying binary among the files on `PATH`
rather than with `command -v`, so the alias does not loop back into
itself. Each launch prints a dim
one-line banner on stderr (`[claude-iso] running in isolated env (…)`)
so it is obvious which mode the agent is starting in. To bypass the
alias for a single invocation, use `command claude …` or `\claude …`.

The binary is resolved like the wrapper's other commands (`git`, Goose's `node`), never from a directory the session can write:
the launch directory and the directories above it (home, its parents and system install locations such as `/usr` and `/opt/homebrew` aside), temporary directories and `~/.cache`.
Both the `PATH` directory and the file it leads to count.
A match in one of those, such as a project's `node_modules/.bin/claude`, is passed over for the next one on `PATH`;
when there is no other, the launch stops with status 126 and names the path it refused.
Install the command outside those directories, for example in `~/.local/bin`.
A session started in the home directory can write all of it, `~/.local/bin` included.
The launch then still takes a command from there when `PATH` has no other, with a warning; start in a project directory instead.

The trade-off is the same one as any "shadow the binary with a safer
wrapper" pattern: a session you forgot to start in a tracker checkout
also runs with a stripped env, which surprises tools that rely on a
parent-shell credential. If that bites, drop the alias and call
`claude-iso` explicitly when you actually want the isolation.

To inject one credential explicitly for one session:

```bash
# git push session — bring in the gh token for one run
CLAUDE_ISO_ALLOW="GH_TOKEN" GH_TOKEN="$(gh auth token)" claude-iso

# 1Password integration:
CLAUDE_ISO_ALLOW="GH_TOKEN" GH_TOKEN="$(op read 'op://Personal/GitHub/token')" claude-iso
```

The `CLAUDE_ISO_ALLOW` mechanism is opt-in per invocation — no
implicit propagation, no persistent allowlist.

A session started by an IDE extension (the VS Code extension sets
`CLAUDE_CODE_ENTRYPOINT=claude-vscode`) never goes through
`claude-iso`, so the wrapper strips nothing from its environment.
Such a session relies on `sandbox.credentials` for the variables it
lists, and on you not exporting secrets into the shell that starts
the IDE.

### Automatic sandbox allow-paths

Beyond the env-stripping role, `claude-iso` also injects up to two
absolute paths into the session's `sandbox.filesystem.allowRead`
via a one-shot `claude --settings <json>` flag prepended to the
argv. The injection merges with the loaded settings stack at
startup, *before* sandbox initialisation, so the paths take
effect for that session immediately — no on-disk
`settings.local.json` edit, no per-checkout bootstrap, nothing
to clean up afterwards. A stderr banner reports what was added.

**Current-repo auto-allow (always on).** Whenever `claude-iso` is
launched from inside a git working tree, the working-tree root
(resolved via `git rev-parse --show-toplevel`) is added to
`allowRead`. This closes the visibility gap described in
[Project-root coverage in the sandbox allowlists](#project-root-coverage-in-the-sandbox-allowlists)
for the wrapper-launch path: when launched through `claude-iso`,
you do not also need the project root hand-listed in
`<repo>/.claude/settings.local.json` for the agent to be able to
read the source tree. (The settings.local.json fix remains the
right answer for plain `claude` launches — the harness can't
see the wrapper's argv.) Outside a git repo, this is a silent
no-op. The root is added only when it is the nearest directory with
a `.git` above the launch directory and does not hold your home
directory; otherwise the banner says it was not added, for example
when `core.worktree` names another directory.

**Worktree mode (`claude-iso -w` / `claude-iso --worktree`).**
Additive on top of the current-repo auto-allow. When `-w` is on
the argv and `$PWD` is a worktree, the *main* repo (resolved via
`git rev-parse --git-common-dir`) is also added — that path is
otherwise unreachable from a worktree session, because the
sandbox's relative `.` rule covers only the worktree itself.
It is added only when that repo's git directory lists the worktree.
Run inside the main repo, `-w` is effectively a no-op: the
working-tree root and the main repo resolve to the same path
and dedupe into a single `allowRead` entry. Both paths ride
into the session via a single `--settings` injection.

## Sandbox-bypass visibility hook

The Bash tool accepts a `dangerouslyDisableSandbox: true` flag that
lets the model run a single command outside the sandbox — necessary
for the (rare) cases where a legitimate task needs to read or write
a path that the sandbox denies. Claude Code prompts the user before
honouring the bypass, but in a long session the prompt is easy to
skim past, especially when several appear in quick succession.

The framework ships a `PreToolUse` hook in
[`tools/agent-isolation/sandbox-bypass-warn.sh`](../../tools/agent-isolation/sandbox-bypass-warn.sh)
that makes every bypass attempt visually impossible to miss: a bold
red banner with the command and the model's stated reason printed
to stderr, before the permission prompt appears.

The hook is **complementary** to the rest of the secure setup, not a
replacement: it does not prevent a bypass, it just makes the bypass
visible. The user still has to approve the call at the permission
prompt — the banner gives them a fair chance to read what they are
about to approve.

### Why install it user-scope, not project-scope

Unlike the framework's
[`.claude/settings.json`](../../.claude/settings.json) (which is
repo-scoped — only sessions started inside the tracker repo see
it), this hook is most useful in
**`~/.claude/settings.json`** — the user-scope config that applies
to *every* Claude Code session on the host, tracker or otherwise.
A sandbox-bypass attempt is just as worth noticing in an unrelated
project as in the tracker.

Per-project-scope installation is also valid (drop the same hook
entry into a tracker's `.claude/settings.json`) — the trade-off is
narrower coverage in exchange for one fewer file to manage at the
user level.

### Install (user-scope)

```bash
# Copy the hook script from the installed magpie-security-tools plugin,
# which the sandbox cannot write.
mkdir -p ~/.claude/scripts
install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/sandbox-bypass-warn.sh \
    ~/.claude/scripts/sandbox-bypass-warn.sh
```

Without the plugin, see [Installing the scripts from a checkout](#installing-the-scripts-from-a-checkout).

Then wire the hook into `~/.claude/settings.json` under the
`PreToolUse` block, matched on the `Bash` tool. If a `Bash` matcher
already exists (e.g. for an unrelated hook), append to its `hooks`
array rather than creating a second matcher block:

```jsonc
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "~/.claude/scripts/sandbox-bypass-warn.sh"
          }
        ]
      }
    ]
  }
}
```

#### Installing the scripts from a checkout

These scripts run outside the sandbox, so install them only from a source a sandboxed command cannot change.
That is the `magpie-security-tools` plugin, or a checkout through `verified-copy.sh`,
which copies a file or a package directory only when it is exactly what `apache/magpie` has on `main`.
Never use a plain `cp` from a checkout, or a symlink into one.

Without the plugin, run the helper from a fresh clone, in your own terminal:

```bash
git clone https://github.com/apache/magpie.git ~/magpie-install
~/magpie-install/tools/agent-isolation/verified-copy.sh ~/magpie-install \
    tools/agent-isolation/sandbox-bypass-warn.sh ~/.claude/scripts/sandbox-bypass-warn.sh
```

The other scripts on this page install the same way, with their own name in both paths.

### Verify

The hook is exit-code-driven — exit 1 with stderr output means
"show stderr to the user, tool proceeds". To test without a real
bypass:

```bash
echo '{"tool_name":"Bash","tool_input":{"command":"ls ~/.aws","description":"check aws creds","dangerouslyDisableSandbox":true}}' \
    | ~/.claude/scripts/sandbox-bypass-warn.sh; echo "exit=$?"
```

Expected: a four-line red banner on stderr, then `exit=1`. A second
call with `dangerouslyDisableSandbox` set to `false` (or absent
entirely) should produce no output and `exit=0`.

### Trade-offs

- **No block, only visibility.** The hook deliberately exits 1, not
  2 — exit 2 would block the call outright, and that defeats the
  model's ability to do legitimate work the user has just asked for
  (e.g. installing packages outside the project tree). If a stricter
  posture is wanted, change the script's `exit 1` to `exit 2`; the
  consequence is that *every* sandbox-bypass attempt then has to be
  unblocked by editing the hook out, which in practice trains the
  user to skip the safety entirely. Visibility-with-prompt is the
  better steady state.
- **Schema robustness.** The hook greps the JSON payload for
  `"dangerouslyDisableSandbox": true` rather than reading a fixed
  JSON path via `jq`, so it keeps working if Claude Code reshuffles
  where in the payload the flag lives. Cost: a future Claude Code
  release that renames the flag will silently stop firing the hook
  until the regex is updated. Re-run the verification snippet after
  every Claude Code upgrade — same cadence as the
  [Verification](#verification) section below.

## Agent-guard deterministic guard hook

A `PreToolUse` hook that, unlike the bypass-visibility hook above,
**blocks** (not just annotates) a small set of `gh`/`git` commands
that would violate a hard framework rule — protections that must not
depend on the model remembering a `SKILL.md` instruction. The engine
lives in [`tools/agent-guard`](../../tools/agent-guard/README.md) and
ships three **bundled** (universal `git` and `gh`) guards:

- **commit-trailer** — never let a `git commit` carry a
  `Co-Authored-By:` trailer, unless the repository's
  [commit-attribution convention](commit-attribution.md) is
  `co-authored-by` (the default is `Generated-by:`).
- **empty-rebase** — never force-push a branch with no commits over
  its base (an empty push to a PR head auto-closes it and revokes
  write).
- **gh-jq-env** — a `gh --jq` filter works on the JSON GitHub
  returned, never on the environment (`env`, `$ENV`).

The domain-specific guards are **owned by the skills that need them**
and discovered the same way (below) — `skills/pr-management-triage/guards/`
ships **mention** (on a body triage rendered, never `@`-ping a non-author in an author-directed
`gh pr comment`/`gh issue comment`; never `@`-mention anyone in a
`gh pr edit --body` fold; other skills' posts pass) and **mark-ready** (never add `ready for
maintainer review` while CI awaits approval); `skills/security-issue-fix/guards/`
ships **public-surface** (no CVE id, vulnerability class or security-fix
wording in a public commit, tag, pull request, issue, comment, release or
`gh api` write; see [Public-surface scrub](#public-surface-scrub-agent-guard-guard)).

Each guard is overridable per command by a visible inline env
assignment (`MAGPIE_ALLOW_MENTIONS=1 gh pr comment …`, etc.) — the
deny message names the override — except **public-surface**, whose one
override, `MAGPIE_ALLOW_EMBARGO_TERMS=1`, counts only in the environment
the agent starts with; every guard can be disabled wholesale with
`MAGPIE_GUARD_OFF=1` in the hook's own environment (never inline in a
command). The dispatcher is stdlib-only and invoked as
`magpie-python …/agent-guard.py`, fast-pathing everything that is not a
`gh` / `git` command.

### Extensible — any skill can contribute a guard

The hook is **wired once**, by the plugin. Additional guards are
discovered at runtime: the bundled `guards.d`, the `skills/*/guards` of
the family plugins installed beside it (plus any dir in
`$MAGPIE_GUARD_DIRS`). A skill contributes a guard by shipping one
import-free `*.py` file that defines `guard(ctx)` (and an optional
`TRIGGERS` list) — **no `settings.json` change**, and nothing to sync:
a new guard is active as soon as the plugin that ships it is updated.
See the [tool README](../../tools/agent-guard/README.md) for the
contract and `guards.d/no_verify_commit.py` for the template.

### Install

Install the `magpie-agent-guard` plugin — that is the whole installation:

```text
/plugin install magpie-agent-guard@apache-magpie
```

The plugin registers the `PreToolUse` hook on `Bash` and runs the engine
from its own root; nothing is copied into `~/.claude/scripts/` and no
`settings.json` entry is written
([Wiring](../../tools/agent-guard/README.md#wiring)).
**Do not also wire the copy below while the plugin is enabled** — the
guard would run twice on every command.

#### Pre-plugin setups (legacy)

A setup wired before the plugin shipped copied the engine to
`~/.claude/scripts/agent-guard.py` with a `guards.d/` beside it, and
wired this entry into `~/.claude/settings.json`.
**That shape no longer runs:** the engine is a package that imports its
sibling modules, so a lone copy of it blocks every `Bash` call with a
message naming this migration. That holds only when the entry runs it under
`magpie-python`: an older `python3 "$HOME/.claude/scripts/agent-guard.py"`
entry cannot even parse the engine (3.14 syntax) on an older `python3`, exits 1,
and Claude Code then runs every command **unguarded**. Check the entry, not just
the file. Install the plugin, then remove the copy, its
`guards.d/` and the entry; `setup-isolated-setup-update` reports a leftover
one as that migration. For reference, the entry looked like:

```jsonc
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "[ -x \"$HOME/.local/bin/magpie-python\" ] || { l=$(command -p ls -d \"$HOME\"/.claude/plugins/cache/*/magpie-setup/*/launcher/magpie-python 2>/dev/null | command -p sort -V | command -p tail -n 1); printf 'agent-guard: blocked, the Magpie launcher (~/.local/bin/magpie-python) is not installed. Run these in your own terminal, then retry:\\n    uv python install 3.14\\n    install -m 0755 %s ~/.local/bin/magpie-python\\n' \"${l:-<the magpie-setup plugin>/launcher/magpie-python}\" >&2; exit 2; }; magpie-python \"$HOME/.claude/scripts/agent-guard.py\"",
            "timeout": 30
          }
        ]
      }
    ]
  }
}
```

### Verify

Run `/magpie-setup:isolated-setup-verify`, which checks the guard is
wired. To see it refuse something, ask the agent to run a commit with
an AI co-author trailer
(`git commit -m x --trailer "Co-Authored-By: An Agent"`): the
`commit-trailer` guard denies it before it runs, and nothing is committed.

## Public-surface scrub (agent-guard guard)

The `magpie-security` plugin ships the agent-guard guard
[`skills/issue-fix/guards/public_surface.py`](../../plugins/magpie-security/skills/issue-fix/guards/public_surface.py),
which agent-guard runs before every shell command in each harness it covers
(`git commit`, `git tag`, `git merge`, `gh pr create|edit|review|comment|merge|close`, `gh issue create|edit|comment|close`, `gh release create`, `gh api`, and every other `gh` write)
to prevent accidental early disclosure of security vulnerabilities on public surfaces.
The commands it must block and pass are the shared corpus
[`tools/agent-guard/tests/public-surface-corpus.json`](../../tools/agent-guard/tests/public-surface-corpus.json).

### Term canonicalization

The guard does not maintain a private list of forbidden terms. The forbidden
disclosure terms and regex patterns are derived directly from the canonical
single source of truth: `magpie_vcs.publication.DEFAULT_TERMS`
in `tools/vcs/src/magpie_vcs/publication.py`. `tools/dev/sync-forbidden-terms.py`
generates the copy the engine scans with (`agent_guard/forbidden_terms.py`, read
through `ctx.forbidden_terms`), and the pre-commit sync check keeps it current.

### Scoping and fail-closed gates

- **Exemptions come only from what the agent cannot write**:
  Anything that lets a command through unscanned is read from the tracker's committed manifest on GitHub, never from a local file.
  The guard takes the candidate tracker from `tracker_repo` of the manifest committed at `HEAD` of the checkout the command runs in
  (`git show HEAD:.apache-magpie-overrides/project.md`, never the working tree),
  and accepts it only when the tracker's own `.apache-magpie-overrides/project.md` on its default branch on GitHub names itself `tracker_repo`
  and GitHub reports the tracker's `visibility` as `private`.
  The upstream is `upstream_repo` of that GitHub manifest.
  The `HEAD` manifest, `.apache-magpie-local/project.md`, the working-tree manifest, `user.md` and parent directories may only add upstreams
  (and `upstream_clone` marks a directory as upstream), never remove one.
  The lookups run only when a command would otherwise be blocked,
  and every lookup of one command shares one wall-clock budget.
  They run on the host, outside the sandbox, as the user:
  `git show` and `git remote -v` in the directory the command runs in,
  with agent-guard's `-c` pins (no fsmonitor, hooks, ssh command or submodules from the repository's config, only the https and ssh transports),
  `-c protocol.ext.allow=never -c protocol.file.allow=never`, which a repository's own `protocol.<name>.allow` cannot re-enable,
  `--no-lazy-fetch` and `GIT_NO_LAZY_FETCH=1`, so a crafted `.git/config` or a partial clone runs no program and fetches nothing;
  and `gh api` reads of the tracker, of each upstream and of each repository about to pass as unrelated, authenticated as the user,
  on `gh`'s default host, as the `gh` command itself uses.
  `git` before 2.44 does not know `--no-lazy-fetch` and exits with an error, so with it no command is exempt.
  The lookups are skipped when the command's directory is unknown or a variable may repoint `git` or `gh` (`GH_HOST`, `GH_REPO`, `GIT_DIR`, ...).
  A lookup that fails, times out or returns anything else means no exemption, so the command is scanned.
  The engine implements the rule once, as `ctx.private_destination(repo)`, `ctx.verified_upstreams()`,
  `ctx.remote_repositories()` and `ctx.repository_names(repo)`
  ([agent-guard README](../../tools/agent-guard/README.md#contributing-guards)).
- **Private destination exemption**: A command explicitly targeting the verified tracker (e.g. `-R airflow-s/airflow-s`) is exempt, unless the tracker is also an upstream,
  as is one targeting a private repository the tracker's GitHub manifest lists in `private_repos`
  when that manifest also names `upstream_repo`.
  A command that names no repository (by a repository flag or a pull request or issue URL) gets no exemption of its own unless it is a `git` command whose checkout's remotes are unrelated (below):
  tracker commands that mention a CVE id name `--repo <tracker_repo>`.
  The tracker is named by the manifest committed at `HEAD` of the directory the command runs in,
  so a tracker command run from any other directory (an upstream clone, a worktree without that commit, a scratch directory) is scanned.
- **Upstream repository protection**: Subcommands targeting the public codebase (`upstream_repo`),
  a repository of the same name under another owner (a fork),
  or operating within an upstream working tree are scrubbed.
  A `gh` command targeting another repository (third-party or adopter documentation repositories)
  passes unchecked only when the verified GitHub manifest names the upstream
  and the target is neither it, a local upstream, nor a fork of one;
  otherwise it is scanned.
  GitHub redirects a renamed or transferred repository to its new name, and `gh` follows the redirect,
  so the hook also asks GitHub for the target's current name, its parent's and its source's
  (`gh api repos/<target> --jq '[.full_name, .parent.full_name, .source.full_name]'`)
  and scans the command when any of them is an upstream or a fork of one, or when GitHub does not answer.
  It asks the same for each upstream and adds the names GitHub gives it to the upstreams,
  so a manifest that still names an upstream by its old name keeps the current name scanned;
  when GitHub does not answer for an upstream, nothing passes as unrelated.
  A local `upstream_repo` written as a URL (any user or port included), as `user@host:owner/name`,
  as `github.com/owner/name` or as `owner/name.git`
  counts as its plain `owner/name` when the host is github.com, or absent, and the path is exactly `owner/name`.
  After a URL scheme or `user@host:` the next segment is always the host;
  without one, a first segment with a dot is the host.
  Only the value's first word is read,
  and a first word that names no repository, such as `TBD`, `see: owner/name` or an absolute local path, adds no upstream;
  a relative or `~` path counts by its last segment, like any value that is not exactly owner/name.
  A host without a dot followed by a single segment, such as `https://gitserver/name` or `git@gitserver:name`,
  adds no upstream, since `gitserver/name` would read as a plain `owner/name`.
  Any other value (on another host, such as `ghe.example.com/owner/name`, `git@ghe.example.com:name`
  or `https://gitserver/owner/name`,
  or a path that is not exactly `owner/name`, such as `github.com/owner`) is never looked up,
  and a repository named as its last segment, under any owner, is scanned.
  Each of these lookups is a `gh api` call on the host, and the agent can add remotes or upstreams at will,
  so a command in a checkout with more than four distinct remote repositories (for the remote pass below),
  or in a project with more than four upstreams, is scanned without them.
  The target must be written as a plain `owner/name`:
  `gh` also accepts `HOST/OWNER/REPO`, a URL or `owner/name.git` for the same repository,
  so a target in any of those spellings is scanned, the tracker included,
  and so is an `owner/name.wiki` target, a repository's wiki,
  and a target whose owner has a dot, which names a host, never a GitHub owner.
- **Remote pass for git commands**: A `git commit`, `git tag` or `git merge` passes unchecked
  in a checkout whose remotes, as `git remote -v` resolves them (after `insteadOf`, `pushInsteadOf` and `pushurl`),
  are each a plain `owner/name` remote that is neither the verified upstream, a local upstream, nor a fork of one,
  under any name GitHub gives it, as for a target,
  under the same verified GitHub manifest; a local-path remote, a wiki remote or one the hook cannot read means it is scanned.
  A partial clone's `git remote -v` filter note (`(fetch) [blob:none]`) is read like any other line.
  A `gh` command without a repository flag never passes this way:
  `gh` also picks its repository from `remote.<name>.gh-resolved` and ssh host aliases in agent-writable config.
  Where the harness names no directory for the command, the line starts in the hook's own directory,
  which is only where the session started, so there is no remote pass at all.
- **What the exemptions cost**: Because nothing local can exempt a command,
  a user without read access to the tracker on GitHub gets no exemption and no unrelated-repository pass,
  and a tracker manifest on GitHub whose `tracker_repo` or `upstream_repo` cell holds anything besides `owner/name` slugs
  (a YAML form, a placeholder, or a note such as `(derived from the git remote)`) declares nothing,
  which turns the tracker exemption or the unrelated-repository pass off.
  The `upstream_repo` and `tracker_repo` rows of the template are therefore slug-only.
  A repository that passes as unrelated must exist on `gh`'s default host (github.com unless `gh` is logged in to a single other host) and be readable by the user,
  and a remote counts only when its URL names `github.com`,
  so a remote on another host, or behind an ssh host alias, is scanned, like a `gh` target on another host.
  With `git` older than 2.44 nothing is exempt.
- **Simple commands only**: The tracker exemption and the unrelated-repository pass apply
  only to a *simple* `gh` command, one the guard reads exactly as `gh` will; every other
  command is scanned (a scan blocks only when a forbidden term is present). Simple means:
  the group and verb are known and only `-R` / `--repo` came before the verb (`gh -R x pr
  create`, `gh pr -R x create`); at most one repository flag; no `--`; none of
  `` $ ` { } * ? [ `` where the shell can still act on it (outside quotes, or `$` / a backtick
  inside double quotes; `$'...'` and `$"..."` count); every other flag has the same arity in
  every `gh` command (an ambiguous short flag such as `-a`, `-r`, `-l`, `-d`, an unknown
  flag, `--hostname`, or grouped short flags make it not simple); no positional holding `/`
  together with a repository flag, and without one only a single exact
  `https://github.com/<owner>/<repo>/(pull|issues)/<n>` URL (another host, a trailing path,
  `owner/repo#7` or `owner/repo` disqualify); no `GH_HOST`,
  `GH_CONFIG_DIR`, `GH_ENTERPRISE_TOKEN`, `GITHUB_ENTERPRISE_TOKEN`, `HOME` or
  `XDG_CONFIG_HOME` set for the command, none of them but `HOME` inherited by the agent
  (an inherited `XDG_CONFIG_HOME` included, deliberately), no earlier segment of the
  line that may have changed the environment or the repository's configuration
  (agent-guard's `ctx.repository_redirected`: anything but a short list of read-only
  commands, so `export`, `declare`, `read`, `alias`, an assignment, `eval` and `source`
  all count), and no wrapper (`env`, `command`, `sudo`, `nohup`, ...).
  A flag's value is never read as a repository flag (`--body "-Rx/y"` is text).
  A `pr`, `issue`, `release`, `gist` or `repo` command whose verb is hidden behind another
  flag, or whose verb writes but has no parser of its own (`gh issue develop`, `gh gist
  create`, `gh release edit`, ...), is scanned whole: every word, every file a file flag
  names in any spelling (`-F x`, `-Fx`, `--body-file=x`, `--notes-file=x`; unreadable fails
  closed), and every word that names a file (one that exists but cannot be read fails
  closed). Only `view`, `list`, `status` and
  `diff` are left alone. `gh release create` scans its tag and asset names, after any
  repository flag, and reads its assets.
  An alias `gh` lists for a publishing verb
  (`gh pr new`, `gh issue new`, `gh release new`, `gh gist new`, `gh repo new`)
  is read as that verb. An unquoted brace expansion (`{a,b}`, `{1..3}`) in a `gh` command is
  dynamic input and fails closed.
- **Framework names on the framework repository**: On a command provably aimed at
  `apache/magpie` itself (an explicit `--repo apache/magpie`, or a checkout whose remote
  is the upstream and whose directory is trusted; never anything in the message), the
  exact security-family skill, tool and file names listed in
  `magpie_vcs.publication.FRAMEWORK_IDENTIFIERS` (`generate-cve-json`, `cve-tool`,
  `github-advisory.md`, `dependency-vulnerability-audit`, …) are cut out before the scan,
  since the framework's public tree shows them anyway. On the same target the bare word
  `CVE` / `CVEs` (`magpie_vcs.publication.FRAMEWORK_ALLOWED_TERMS`) is not reported
  either, when the target is also trusted (a simple `gh` command that no environment
  variable or earlier segment can steer elsewhere): the framework builds the tooling for
  these records and has to name them.
  The checkout case still reads its upstream from local values (`upstream_repo`, `upstream_clone` and `.git/config`), not the verified GitHub manifest;
  the always-scanned terms (a CVE id, security-fix framing) are unaffected.
  Every other word is still scanned, a CVE id and security-fix framing are matched on
  the text as written, every other term (`vulnerability`, `advisory`, `exploit`, …)
  still blocks, and on any other repository the same names and the bare word block as
  before. `vetted-op-git git-pr-create` applies the same rule when the approved policy's
  upstream is `apache/magpie`.
- **`cd <dir>` transition tracking**: Each command runs in the directory agent-guard
  tracks for it (`ctx.cwd`).
  A plain `cd` moves the commands after it,
  and a `cd` inside an `&&` chain moves the commands that chain still joins
  (`cd ../upstream && git commit -m "..."`, `true && cd ../upstream && git commit -m "..."`).
  Where the shell may disagree, the directory is unknown:
  a `cd` that may not run (after an `||`, or past the end of its `&&` chain),
  one that may fail (`cd x || exit`), one in a pipeline, inside a `{ … }` group,
  after `pushd`, `eval` or `source`, and the other cases the
  [agent-guard README](../../tools/agent-guard/README.md) lists.
  A command whose directory is unknown gets no exemption,
  and a relative file it would upload cannot be read, so it blocks.
- **Deterministic git remote verification**: Repository scope is determined by
  reading `.git/config` remotes rather than directory-name substring heuristics;
  a remote read this way only widens the scan (an upstream remote), and the remote pass reads `git remote -v`.
  The pass covers the configured remotes `git remote -v` lists when the commit is made, nothing else a later push may use:
  a remote added afterwards, `git push <url>`,
  a `branch.<name>.remote`, `branch.<name>.pushRemote` or `remote.pushDefault` set to a URL,
  and a legacy `.git/remotes/<name>` or `.git/branches/<name>` file, which `git remote -v` does not list.
  Refusing the pass when those are present would not close the gap, since the agent can add any of them after the commit,
  so the hook does not inspect them.
- **Fail-closed on indeterminate scope**: If the target repository scope cannot
  be verified deterministically, commands containing embargo terms fail closed.
- **Fail-closed on unreadable files**: Invocations referencing message files
  (`-F <file>` / `--file` / `--body-file`) fail closed if the referenced file cannot
  be read.
  So do the files `gh` uploads (`gh gist create|edit`, `gh release create|upload` assets).
  A plain upload name with no file behind it is skipped, since `gh` then fails before it uploads anything;
  a pattern the shell or `gh` expands (`*`, `?`, `[`), a name starting with `~`
  and a relative name in an unknown directory fail closed.
  So does any other word of a command scanned whole that names a file that exists but cannot be read.
- **Fail-closed on dynamic input**: Commands constructing commit or PR content
  dynamically via variables (`$VAR`), command substitution (`$(...)`), stdin pipes
  (`-`), or automatic reuse (`git commit --amend` without an explicit message,
  `gh pr create --fill`) cannot be verified statically and fail closed. The block
  explanation instructs providing text explicitly or via an inspectable message file
  (`-F <file>`).

### Trade-offs and runtime characteristics

The public-surface scrub is a deterministic guard against **accidental**
public disclosure of embargoed security information, not a boundary against
deliberate circumvention. A command running in a shell can always write to
temporary files, pipe through external helpers, or execute dynamic subshells
that cannot be fully predicted before execution. The guard documents these
boundaries rather than chasing dynamic time-of-check-to-time-of-use (TOCTOU)
scenarios: it fails closed on unresolvable shapes and indeterminate inputs,
while relying on collaborator review for anything outside its deterministic
static scope.

- **Unsandboxed execution**: agent-guard runs as the harness's pre-command hook,
  outside the sandbox the command itself runs in.
- **Another readable tracker decides what is unrelated**: The tracker is the one the manifest committed at `HEAD`
  of the command's directory names.
  In a checkout the agent made itself, or after a local commit in the real one,
  that `HEAD` manifest can name any private tracker the user can read on GitHub, such as another project's tracker,
  and that tracker's own GitHub manifest confirms it; no repository has to be created.
  Its `upstream_repo` then decides what is unrelated,
  so the real upstream passes as unrelated, both as a `gh` target and in the remote pass.
  Only the unrelated-repository pass is affected:
  the private-destination exemption exempts only a destination GitHub reports private,
  so there the same `HEAD` manifest lets text reach only another private repository.
- **File inspection**: The guard reads the message files a command names
  (`-F <file>`, `--body-file`, `--notes-file`, `gh api` `@file` and `--input`)
  and the files `gh gist` and `gh release` upload
  from the command's directory before the command runs; a file an earlier
  command on the same line may have written (a command other than a short read-only list,
  or any output redirection outside quotes, `>/tmp/msg printf ...`, `2>`, `3>`, `&>` included)
  is dynamic input.
  The command's own input under any name (`-`, `/dev/stdin`, `/dev/fd/N`, `/proc/<pid>/fd/N`) is dynamic input:
  the hook's input is not the command's.
  A `gh gist create` that names no file uploads its input, so it is dynamic input too.
  Where a `<` redirection names the file that input comes from,
  a `-` the command reads as its input (`-F -`, `--body-file -`, `--notes-file -`, the file of a `gh gist create|edit`)
  and a `gh gist create` that names no file read that file instead
  (`gh gist create --desc "<desc>" - < /tmp/body.md`; `/dev/null` reads as empty).
  When more than one `<` feeds that input, bash reads the last file and zsh reads every one in turn,
  so the guard reads them all;
  a heredoc, a here-string or `<&` among them is dynamic input.
  A `<` on another descriptor (`3<`) is not that input.
  The descriptor rule is bash's:
  zsh reads a descriptor of more than one digit (`10<`) or one a line continuation joins to its operator as an argument,
  and bash 3.2 has no `{fd}`, so agent-guard refuses such a redirection on a `git` or `gh` command,
  and the guard reads one behind a wrapper as dynamic input.
  Where `gh` opens a file named `-` (a release asset, `gh gist edit -a -`), that file is read.
  The shell's redirections are taken out of the command before its flags are read:
  each word written with an unquoted operator (`2>/dev/null`, `< body.md`), and the file after an operator that stands alone.
  Their words are scanned all the same.
  An unquoted `<` or `>` ends the word written before it,
  unless that word is the operator's descriptor (`2>`, `{fd}<`, a `0` that a line continuation joins to its `<`),
  so `-R org/proj<notes.md` and `-m ''<notes.md` are each an argument followed by a redirection.
  So does an `&` that starts `&>` or `&>>`, in bash and zsh alike (`notes.md&>/dev/null`).
  Where bash and zsh split a line differently, the guard reads the words of both.
  After `>&` or `<&`, bash reads a `-` as the close it names and starts a new word after it
  (`>&--t` is `>&-` and `-t`), where zsh reads one redirection to a file.
  zsh's numeric glob (`<->`, `<1-9>`) continues its word, where bash reads two redirections:
  the word before it ends as bash reads it,
  and the glob is a file name the guard cannot know, which is dynamic input.
  A quoted word that only looks like one (`--body "<!-- pr-triage -->"`, `'>'`) is an argument like any other.
  Flags are read as `gh` reads them: in a cluster of short flags (`-pd`, `-dt`),
  the first that takes a value takes the rest of the word or the next word,
  and a lone short flag that takes a value takes the next word,
  whether the guard reads that flag or not (`-H feat`, `-l bug`).
  On `gh pr|issue create|edit|comment`, the `--attach` value is scanned whole:
  `gh` adds the image to the body under the alt text after its `#`, or under its file name when there is none.
  Only a regular file of at most 1 MiB is read, opened without blocking;
  a FIFO, a device, a directory or a larger file counts as unreadable, which blocks.
- **Human-only escape hatch**: When legitimate post-coordinated-disclosure
  maintenance requires mentioning CVE IDs or vulnerability terms on public surfaces,
  a human maintainer sets `MAGPIE_ALLOW_EMBARGO_TERMS=1` in the environment
  before starting the session; any value but exactly `1` leaves the scrub on. The escape hatch serves as a zero-token deterministic
  guard against accidental leaks; inline environment variables passed to the command
  line (e.g. `MAGPIE_ALLOW_EMBARGO_TERMS=1 git commit ...`) are ignored by the guard.
- **Command names in any letter case**: On a case-insensitive filesystem (macOS, Windows),
  `GIT commit` and `Gh pr create` run `git` and `gh`,
  so agent-guard reads `git`, `gh` and the opaque wrappers in any letter case as those commands for every guard.
- **Word boundaries are ASCII**: The default terms are matched with `re.IGNORECASE | re.ASCII`,
  so a CJK, Hangul or accented letter right next to a term is a boundary (`修复CVE-2026-1234漏洞` blocks).
- **Known limits**: The guard does not read these shapes, a gap the Claude Code mod it replaces had too:
  - git long-option abbreviations (`--mess`, `--fil=`) are not expanded, so their text is not read;
  - a wrapper that takes its command as one string (`script -c`, `su -c`, `ssh host`)
    or that agent-guard neither looks through nor tags as opaque hides the command;
  - a `gh` group word that comes from an expansion (a shell function `gh "$@"`) is not read;
  - `gh label create`, `gh project item-create` and `gh workflow run -f` values are not scanned;
  - label values and `--head` branch names are not scanned,
    nor are the other values that name what already exists on GitHub
    (`--base`, `--milestone`, `--project`, `--reviewer`, `--assignee`, `gh release create --target`);
  - `--template`, `--recover` and `--editor` are not read, since `gh` takes them only at a terminal.
  Each is a way to write a term deliberately, which the guard does not claim to stop.

## Review findings curation mod (Claude Code plugin / hook)

For Claude Code harnesses using the `magpie-pr-management` plugin, the review findings interactive pane mod ([`plugins/magpie-pr-management/hooks/review-findings.ts`](../../plugins/magpie-pr-management/hooks/review-findings.ts)) provides an interactive terminal overview of findings during PR review triage and synchronizes maintainer curation decisions directly to disk beside the findings file.

### Unsandboxed filesystem writes (`$.fs.write`)

As established in [`docs/when-to-use-mods.md`](../when-to-use-mods.md), Claude Code mod hooks run outside the container sandbox with direct user privileges.
The review findings mod introduces the framework's first use of `$.fs.write` in a mod hook.

- **Rationale**: The mod communicates maintainer curation decisions (action toggles, inline keep selections, and edited review bodies) to the downstream deterministic CLI tool (`pr-management code-review render`) running in subsequent skill steps.
  Writing sidecars avoids spawning background daemons, opening IPC sockets, or modifying global environment state.
- **Write boundaries and unsandboxed execution**: Because Claude Code mod hooks execute outside the container sandbox with user privileges, `$.fs.write` targets the host filesystem directly.
  The write destination is the directory of the `--findings` path intercepted from the preceding `code-review disposition` command (typically the session or scratch directory).
  Sidecar creation is strictly restricted to sibling files (`<file>.curated.json` and `<file>.curated.keep`) beside an existing findings file.
  Only a choice the maintainer makes in the pane or with `/magpie-findings` starts a write; a `disposition` command only reads.
  Invalidation markers update existing sidecar paths when such a write fails or finds no findings.
  To prevent symlink traversal outside the intended directory, writes refuse to follow paths that exist as symbolic links or non-regular files.
  The fixed `.curated.*` suffixes and existence precheck ensure executable scripts, dotfiles, or unrelated system files are never overwritten.
- **Fail-open design and clean fallback**: Filesystem write operations are non-blocking and fail open.
  If `$.fs.write` encounters permission errors, read-only volumes, or quota exhaustion, execution never halts or crashes.
  Instead, the failure records `syncError` in state, displays an explicit warning in the interactive pane footer and `/magpie-findings status`, and invalidates partial sidecars on disk.
  Downstream skill steps fall back cleanly to original findings and the interactive sequential text picker prompt.
- **Self-invalidation lifecycle**: Because the Claude Code mod filesystem API provides no `remove` or `unlink` methods, sidecars manage their lifecycle via deterministic self-invalidation rather than file deletion.
  The curated JSON payload embeds the active PR number and the source findings file's SHA-256 digest in a metadata envelope.
  When a write fails or finds no findings, the hook writes explicit invalidation markers to disk.
  When a disposition re-run finds sidecars that do not match the decisions in the pane, it leaves them as they are, and the pane and `/magpie-findings status` say the decisions are not saved until the maintainer makes a choice.
  Downstream CLI tools (`render`) validate the PR number and source hash directly before loading `<file>.curated.json`, ensuring stale, orphaned, or invalidated curation files are refused or bypassed.

## Duplicate candidate picker mod (Claude Code plugin / hook)

For Claude Code harnesses using the `magpie-issue` plugin, the duplicate candidate interactive pane mod ([`plugins/magpie-issue/hooks/duplicate-picker.ts`](../../plugins/magpie-issue/hooks/duplicate-picker.ts)) provides an interactive terminal overview of candidate duplicates during issue triage and deduplication.
Communication between the skill and the mod uses two-way filesystem IPC via gitignored session files.
The capability surface is strictly scoped to reactive session state, UI pane rendering, reading candidate files (`$.fs.read`), and staging curated decision files (`$.fs.write`).

- **Filesystem IPC and permission boundaries**: The mod reads candidate payloads from `.magpie-issue-candidates-<target>.json` and writes staged decisions to `.magpie-issue-decision-<target>.json`.
  The `Write` and `Bash` hooks call `next(e)` and only hydrate from `.magpie-issue-candidates-<target>.json` in the session working directory; other paths or traversal attempts are ignored (not blocked).
  Both file patterns are excluded by `.gitignore` in this framework repository; in an adopting tracker repository without matching ignore entries, session files remain untracked-but-committable working tree files cleaned up at the end of the deduplication workflow (Step 4 or Step 3 on cancel).
  To prevent symlink traversal outside the intended directory, both candidate reads (`hydrateCandidatesFromFile`) and decision writes (`safeWriteDecisionFile`) pre-check the target path via `$.fs.stat` (`classifyWriteTarget`) and refuse symbolic links and non-regular files.
  Fresh hydration invalidates any prior decision file on disk, and decision writes are serialized per target issue so the file on disk matches the pane.
  The decision file embeds `source_candidates_sha256` matching the candidates payload digest; Step 2 (Decision file resolution) validates this hash against the active candidates payload before loading and bypasses any stale, mismatched, or invalidated decision file left by prior or interrupted runs.
- **Threat model and untrusted content boundaries**: Inbound candidate issue titles, excerpts, and author handles are untrusted external data.
  The mod strictly sanitizes text, stripping ANSI escapes, control codes, zero-width characters, and Unicode bidirectional overrides while preserving legitimate syntax like `Map<String, Foo>`.
  It renders inert text components within the UI pane, never evaluates issue content as instructions, and never executes unverified scripts.
- **State boundary and human sign-off**: The mod uses an isolated reactive session atom (`magpie-issue.duplicatePickerState`) reset on `session.start`.
  Adhering to the framework requirement that every agent-authored proposal requires human sign-off, an untouched state remains in `reviewing` status and never drops or closes candidate issues.
  Candidates are only marked for closure upon deliberate maintainer action via interactive buttons ("Keep Target" or "Set as Kept").
  Dismissed candidates provide a `Restore` button to undo accidental dismissals, and pressing a kept selection a second time clears the selection back to unselected.
  Pane interactions only stage a local decision file; they never trigger autonomous GitHub API calls or issue closures without explicit maintainer sign-off in the skill workflow.

## Multi-agent review comparison pane mod (Claude Code plugin / hook)

For Claude Code harnesses using the `magpie-pairing` plugin, the multi-agent review comparison pane mod ([`plugins/magpie-pairing/hooks/multi-agent-review-pane.ts`](../../plugins/magpie-pairing/hooks/multi-agent-review-pane.ts)) provides an interactive side pane comparing findings across three independent review axes (`Correctness`, `Security`, `Conventions`) during pre-flight self-reviews.
The mod integrates with the `multi-agent-review` skill via filesystem IPC (`.magpie-pairing-review-<sha>.json` and `.magpie-pairing-decision-<sha>.json`), `$.ui.open({ component: 'Pane' })`, and `ui.press` event routing for human curation (`[Accept]`, `[Dismiss]`, `[Reset]`).

- **Filesystem IPC and path confinement**: The skill stages `.magpie-pairing-review-<sha>.json` and notifies the mod via a contained `test -f` check. The mod validates path confinement (`isConfinedReviewPath`), verifies write target safety (`classifyWriteTarget` rejects symlinks, non-files, and escapes), verifies payload digest integrity (`computePayloadHash`), hydrates the reactive session atom (`magpie-pairing.multiAgentReviewState`), and writes curated developer decisions to `.magpie-pairing-decision-<sha>.json`.
- **Threat model and untrusted content boundaries**: External diff content and finding summaries are strictly sanitized against ANSI escapes, C0/C1 control codes, zero-width characters, and Unicode bidirectional overrides while preserving legitimate quotes and syntax in inert `Text` nodes. Prompt-injection attempts detected by sub-agents are recorded in `injection_attempts` and elevated to blocking security findings in the pane model without duplicate correctness findings.
- **State boundary and human sign-off**: The mod uses an isolated reactive session atom (`magpie-pairing.multiAgentReviewState`), reset on `session.start` and auto-dismissed on mutating `git` commands (writing an invalidation marker to disk). Findings are curated via interactive buttons (`[Accept]`, `[Dismiss]`, `[Reset]`) and never perform external network or Git writes.

## Local security triage queue pane mod (Claude Code plugin / hook)

For Claude Code harnesses using the `magpie-security` plugin, the local security triage queue pane mod ([`plugins/magpie-security/hooks/security-triage-queue-pane.ts`](../../plugins/magpie-security/hooks/security-triage-queue-pane.ts)) provides a `/magpie-security-queue` command, `Write`/`Bash` `tool.call` auto-hydration, and interactive `Pane` UI (`[All]`, `[Needs Sync]`, `[Needs CVE]`, `[Ready]`) with single-click skill launcher buttons (`[Sync]`, `[Allocate CVE]`, `[Triage]`).
The mod reads `.magpie-security-triage-queue.json` (`$.fs.read` + `$.ui.open`) when written by `security-issue-sync`, `security-cve-allocate`, or `security-issue-triage`, or via `/magpie-security-queue`, maintains the session state atom (`magpie-security.triageQueueState`), sanitizes advisory text, enforces strict path confinement and symlink/non-regular file checks, and stages launcher actions locally.

- **Local-only filesystem IPC and embargo protection**: All data remains local with zero network or subprocess calls.
  Path strings are confined by `isConfinedQueuePath` to `.magpie-security-triage-queue.json` and `.magpie-security-triage-action.json` under the active workspace root.
  To prevent symlink traversal outside the intended directory, both queue reads and action writes pre-check targets via `$.fs.stat` (`classifyWriteTarget`) and refuse symbolic links and non-regular files.
  Both filenames are excluded by `.gitignore` in this framework repository; adopter tracker repositories must configure matching ignore entries or clean up session files before staging.
  Staged launcher action payloads contain only `{ itemId, skill, command, stagedAt }` without advisory titles.
- **Untrusted content boundaries and command safety**: Advisory titles and IDs are sanitized against ANSI escapes, C0/C1 control codes, zero-width characters, and Unicode bidirectional overrides while preserving quotes in inert `Text` nodes.
  Launcher buttons validate `itemId` against `/^[A-Za-z0-9#._-]{1,40}$/`, allowlisted skill names, and active `state.items` membership, staging commands locally without auto-executing them.

## Contributor activity sweep pane mod (Claude Code plugin / hook)

For Claude Code harnesses using the `magpie-contributor-growth` plugin, the contributor activity sweep pane mod ([`plugins/magpie-contributor-growth/hooks/contributor-sweep-pane.ts`](../../plugins/magpie-contributor-growth/hooks/contributor-sweep-pane.ts)) provides a `/magpie-contributor-queue` command, `Write`/`Bash` `tool.call` auto-hydration, and interactive `Pane` UI listing candidates in case-insensitive alphabetical order by GitHub handle with per-candidate launcher buttons (`[Sweep]`, `[Nominate]`) and plain activity counts (no readiness verdict, stage, or ranking).
Part 1 ships the `/magpie-contributor-queue` reader, `Write`/`Bash` auto-hydration, session state atom (`magpie-contributor-growth.contributorSweepState`), sanitizer, strict path confinement, symlink/non-regular file checks, and launcher action staging; skill-side emission of `.magpie-contributor-sweep-queue.json` will follow in Part 2.

- **Local-only personal-layer IPC and privacy boundary**: All data remains local with zero network or subprocess calls.
  Path strings are confined by `resolvePersonalLayerDir` and `isConfinedContributorPath` to `.magpie-contributor-sweep-queue.json` and `.magpie-contributor-sweep-action.json` under `<git-common-dir>/apache-magpie/` (supporting linked worktrees via `commondir` and refusing symlinked `.git`), so neither file can be staged or committed in an adopter checkout.
  Both reads and writes pre-check targets via `$.fs.stat` (`classifyWriteTarget`) to refuse symbolic links and non-regular files.
  Staged launcher action payloads contain only `{ handle, skill, command, stagedAt }` without private candidate notes.
- **Untrusted content boundaries and command safety**: Candidate handles, display names, and notes are sanitized against ANSI escapes, C0/C1 control codes, zero-width characters, and Unicode bidirectional overrides while preserving quotes in inert `Text` nodes.
  Launcher buttons validate GitHub handles against `/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/`, allowlisted skill names (`activity-sweep`, `nomination`), and active `state.items` membership, staging commands locally without auto-executing them.

## Sandbox-error hint hook

Companion to the *Sandbox-bypass visibility hook* above — a
`PostToolUse` hook that fires **after** every Bash tool call and
scans the result for the known sandbox-shaped error signatures
catalogued in
[`sandbox-troubleshooting.md`](sandbox-troubleshooting.md).
On a match, prints a `[sandbox-hint] …` line to stderr pointing
at the matching catalog entry. The tool's actual outcome is
unchanged — the hook is purely an annotation layer that surfaces
the catalog reference at the moment of failure, so the agent (or
the user) does not have to remember the catalog exists.

### Why install it

The catalog (PR #291) and the diagnostic skill
[`setup-isolated-setup-doctor`](../../plugins/magpie-setup/skills/isolated-setup-doctor/SKILL.md)
(PR #292) cover the same ground but require explicit
recall — *"my SSH push failed; let me check the catalog"* or
*"let me run the doctor"*. The hint hook closes the loop by
making the catalog reference appear next to the error
automatically. Seven classes of failure are recognised today:

| Error signature | Catalog anchor |
|---|---|
| `Could not open a connection to your authentication agent` / `agent refused operation` / `ssh-add: error fetching identities` / `Permission denied (publickey)` | [SSH agent / Yubikey unreachable](sandbox-troubleshooting.md#ssh-agent--yubikey-appears-unreachable-from-inside-the-sandbox) |
| `Cannot connect to the Docker daemon` / `open /var/run/docker.sock: operation not permitted` / `Cannot connect to Podman` / podman `connect: permission denied` | [Docker / Podman socket denied](sandbox-troubleshooting.md#docker--podman-command-fails-with-a-socket-error) |
| `container-gateway: …; see docs/setup/sandbox-troubleshooting.md…` / `unable to upgrade to h2c, received 403` | [Container gateway policy refusal](sandbox-troubleshooting.md#docker--podman-command-fails-with-a-socket-error) |
| `127.0.0.1 … Permission denied` / `Operation not permitted … bind` / `Errno 49 … assign requested address` / `Connection refused … 127.0.0.1` | [Localhost port-bind blocked](sandbox-troubleshooting.md#test-cannot-bind-to-a-localhost-port) |
| `/tmp/…: Read-only file system` / `mktemp: failed to create` | [Temp files fail under `/tmp`](sandbox-troubleshooting.md#temp-files-fail-with-read-only-file-system-under-tmp) |
| `x509: OSStatus -26276` / `HTTP 401: Requires authentication (https://api.github.com…` / `gh` `failed to read configuration` | [`gh` ran inside the sandbox](sandbox-troubleshooting.md#gh-fails-with-tls-osstatus--26276-or-http-401-inside-the-sandbox) |
| `command not found: prek` / `uv: command not found` (also `uvx`) | [`prek` or `uv` not found inside the sandbox](sandbox-troubleshooting.md#prek-or-uv-not-found-or-cannot-write-its-cache-inside-the-sandbox) |

The hint also tells the user to run
`/magpie-setup:isolated-setup-doctor` for a structured probe of all
eight failure modes, so a single mid-flow failure can lead to a
broader sandbox health-check.

### Why install it user-scope, not project-scope

Same reasoning as the bypass-warn hook: the failure signatures
the hook detects are not framework-specific — they show up in any
sandboxed Bash session against any project. Putting the hook in
`~/.claude/settings.json` makes the hint fire across every
project on the host, including adopters that have not (yet)
adopted the framework. Project-scope wiring would leave
unrelated sessions silent.

### Install (user-scope)

```bash
mkdir -p ~/.claude/scripts
install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/sandbox-error-hint.sh \
    ~/.claude/scripts/sandbox-error-hint.sh
```

Without the plugin, see [Installing the scripts from a checkout](#installing-the-scripts-from-a-checkout).

Then wire under `PostToolUse` with a `Bash` matcher. If a
`PostToolUse` `Bash` matcher already exists for another hook,
append to its `hooks` array rather than creating a second
matcher block:

```jsonc
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "~/.claude/scripts/sandbox-error-hint.sh"
          }
        ]
      }
    ]
  }
}
```

### Verify

The hook is exit-code-driven — exit 1 with stderr output means
"surface stderr to the user as a tool-result hint". To test
without a real failure:

```bash
echo '{"tool_name":"Bash","tool_response":{"stdout":"","stderr":"Could not open a connection to your authentication agent."}}' \
    | ~/.claude/scripts/sandbox-error-hint.sh; echo "exit=$?"
```

Expected: a yellow `[sandbox-hint] SSH agent / Yubikey appears
unreachable …` line on stderr, then `exit=1`. A second call with
benign tool output (e.g. `"stdout":"hello world","stderr":""`)
should produce no output and `exit=0`.

### Trade-offs

- **Pattern-matched, not semantic.** The hook recognises literal
  error strings; it does not know *why* a tool call failed. A
  failure mode dressed up in a userland framework's generic error
  ("test failed", "build error") slips past silently. The
  doctor skill is the catch-all when the hint does not fire and
  the user suspects a sandbox issue.
- **Pattern set must stay in lock-step with the catalog.** When a
  new entry lands in [`sandbox-troubleshooting.md`](sandbox-troubleshooting.md),
  add a matching `match … hint=…` branch to the script. The
  catalog is the source of truth; the hook is the discoverability
  layer.
- **Fail-open by design.** Any unexpected JSON shape, missing
  `tool_response`, missing `jq`, or other parse failure exits 0
  silently. A broken hint must never break a legitimate tool
  call. Cost: a future Claude Code hook-schema change can silently
  stop the hook from firing; re-run the verification snippet
  above after every Claude Code upgrade.
- **Non-blocking.** The hook exits 1, not 2 — the tool call
  result is unchanged. The hint is informational; the user
  decides whether to apply the catalog's remediation.

## Sandbox-state status line

The Claude Code terminal footer (`statusLine`) is the
always-visible bottom-of-window line that renders the model name,
context usage, and any custom information you wire in. It is the
right place to surface whether the sandbox is currently active for
this session — a session that is inadvertently running with
`sandbox.enabled` unset (or globally bypassed) cannot then drift
unnoticed for hours.

The framework ships
[`tools/agent-isolation/sandbox-status-line.sh`](../../tools/agent-isolation/sandbox-status-line.sh)
to render exactly that, leading with the sandbox tag.

**Claude Code only**, unlike the harness-agnostic helpers beside it:
the script is wired through Claude Code's `statusLine` setting, is fed
Claude Code's statusLine payload on stdin, and reads Claude Code's
`sandbox.enabled` schema. No other harness the framework supports has a
status-line hook of that shape — Codex, Antigravity, OpenCode and Kiro carry
their sandbox posture in their own config and surface it, where they
surface it at all, through their own UI. A harness that grows one gets
its own helper; see
[`docs/adapters/add-a-harness.md`](../adapters/add-a-harness.md). The
harness-agnostic half of sandbox visibility is the
[bypass-warning hook](#sandbox-bypass-visibility-hook), which fires on
the tool call rather than in the footer.

The tag and the segments that follow it:

- `[sandbox]` in green when the active settings set
  `"sandbox": { "enabled": true }`;
- `[sandbox-auto]` in yellow when they *also* set
  `autoAllowBashIfSandboxed` — sandboxed, but bash inside the sandbox
  skips the per-call allow prompt, which is a wider blast radius and
  worth distinguishing at a glance;
- `[NO SANDBOX]` in bold red when they do not;
- ahead of any of those, a white-on-red `!!! PERMISSIONS SKIPPED !!!`
  when the first `permissions.defaultMode` in the same walk is
  `bypassPermissions`, or an ancestor process's command line carries
  `--dangerously-skip-permissions` or `--permission-mode bypassPermissions`.
  The statusLine payload has no permission mode, so a mode switched on
  in-session is not visible here; the `magpie-setup` plugin's
  `permission-mode-warn.sh` settings hook covers that, printing its warning
  on every prompt. Why the mode is discouraged:
  [Security for your setup](../quick-start/security.md#never-skip-permissions).

After the tag comes the context that tells one session apart from
another when several are open across worktrees and repos:

```text
[sandbox] magpie | feat/status-line * +2 | #1211 Add the agent-guard walkthrough step | Opus 5
```

- **the project folder**, colour-coded by a stable hash of its name, so
  a repo keeps the same colour across sessions — and a linked git
  worktree renders as `<source>/<worktree>` with each half hashed
  independently, whatever the layout: worktrunk's sibling
  `<repo>.<branch>/` directories (the repeated `<repo>.` prefix is
  stripped, so `cpython.gh-156021` reads `cpython/gh-156021`), Claude
  Code's own `.claude/worktrees/<name>`, or a plain `git worktree add`;
  it is always the directory the session was launched in, and only when
  the session has moved to another checkout or worktree does that one
  follow in parentheses (`magpie (fix-thing)`; `<repo>` or
  `<repo>/<worktree>` for another repository);
- **the git branch**, with a dirty marker and ahead/behind against the
  upstream — read from local refs only, no network (changes inside
  submodules are not counted, and a partial clone fetches nothing);
  `?` in place of the dirty marker means the check was skipped
  because the repository's config sets a command, or that it failed;
- **the PR**, number and title, from one cached `gh pr view` per
  branch;
- **the model**.

Every segment degrades to silence on its own: no `gh`, no PR segment;
not a git repo, no branch segment. Nothing errors and nothing blocks —
a hung `gh` call is killed by a portable three-second timeout so the
footer cannot stall.

The script walks the same precedence Claude Code itself uses for
`sandbox.enabled` — project `settings.local.json` first, then
project `settings.json`, then `~/.claude/settings.json` — and
stops at the first file that sets the key (to `true` *or*
`false`). The `/sandbox` slash-command toggle persists to project
`settings.local.json`, so flipping it mid-session is reflected in
the prefix on the next render.
`~/.claude/settings.local.json` is not read: Claude Code does not
load a `settings.local.json` from the home directory, so an
`enabled` there sandboxes nothing, and the footer must not claim
otherwise.

**Linked worktrees.** Claude Code scopes the project of a linked
git worktree to the **main checkout**: that is where `/sandbox`
writes `enabled` and where `.claude/.cc-writes` lands, while
`<cwd>` is the worktree's own directory. A worktree's
`.claude/settings.local.json` normally carries only the
per-worktree filesystem allowlist that
[`sandbox-add-project-root.sh`](#sandbox-add-project-rootsh)
writes — no `enabled` key at all. Walking `<cwd>` alone therefore
falls straight through to user scope, and a session the operator
deliberately switched *out* of the sandbox keeps rendering a green
`[sandbox]` — the exact silent drift this line exists to prevent.
So the walk leads with the main checkout and keeps the working-tree
root ahead of user scope:

```text
<main-checkout>/.claude/settings.local.json   (linked worktree only)
<main-checkout>/.claude/settings.json         (linked worktree only)
<cwd>/.claude/settings.local.json
<cwd>/.claude/settings.json
<worktree-root>/.claude/settings.local.json
<worktree-root>/.claude/settings.json
~/.claude/settings.json
```

The main checkout leads rather than follows because it is the file the
harness itself reads, so it is the only one that can describe the
session. An `enabled` written by hand into a worktree's own settings is
not read by Claude Code at all; preferring it for being "more specific"
would let the line paint a green `[sandbox]` over a session that has
none — the one thing it exists to prevent. This helper may say nothing;
it may not say the wrong thing.

The main checkout is found by comparing `git rev-parse --git-dir`
with `--git-common-dir` — they differ in a linked worktree and
nowhere else. That is a property of git, not of a directory
naming scheme, so it holds for every worktree manager without the
script having to enumerate them: worktrunk's sibling
`<repo>.<branch>/` directories, Claude Code's own
`<source>/.claude/worktrees/<name>`, and a plain `git worktree
add` anywhere on disk.

One layout has no main checkout to find: `git clone --bare` plus
`git worktree add`, where the common dir is `<repo>.git` rather than
`<main>/.git`. Its parent is simply whatever directory happens to
contain the bare repo, so it is not read as project scope — the walk
falls through to user scope, which is the honest answer. The folder
segment still names the repository, taken from the bare directory.

Like the [Sandbox-bypass visibility hook](#sandbox-bypass-visibility-hook),
this is **complementary**, not authoritative — see Trade-offs
below.

**Why user-scope.** Same reasoning as the bypass-warn hook: a
session that runs without the sandbox is just as worth flagging
in an unrelated project as in a tracker. Install in
`~/.claude/settings.json` so the indicator shows in every session
on the host, not only sessions inside a tracker repo whose
project-level `.claude/settings.json` would otherwise have to wire
it itself.

**The mode the tag reflects.** `/sandbox` is where the mode lives, and the
panel offers three:

![The Claude Code /sandbox mode panel: three modes — sandbox with auto-allow (selected), sandbox with regular permissions, and no sandbox — with auto-allow explained as commands running in the sandbox automatically and falling back to regular permissions outside it](../../assets/sandbox-modes.png)

*Auto-allow* runs commands in the sandbox without asking each time and falls
back to the normal permission prompt for anything that has to run outside it.
It is the mode most operators want, and the reason the status line gives it its
own colour rather than folding it into `[sandbox]`: sandboxed and
sandboxed-and-not-asking are different postures, and only one of them is still
asking before each command.

**Install (user-scope).**

```bash
mkdir -p ~/.claude/scripts
install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/sandbox-status-line.sh \
    ~/.claude/scripts/sandbox-status-line.sh
```

Without the plugin, see [Installing the scripts from a checkout](#installing-the-scripts-from-a-checkout).

Wire it into `~/.claude/settings.json` under the `statusLine` key:

```jsonc
{
  "statusLine": {
    "type": "command",
    "command": "~/.claude/scripts/sandbox-status-line.sh"
  }
}
```

If you already maintain your own statusLine, the script writes one
line to stdout and nothing else — call it as one segment of your own
renderer rather than replacing it.

> [!NOTE]
> **There used to be two.** Until 0.2.0 the framework shipped a minimal
> `sandbox-status-line.sh` alongside a `-rich` variant, and documented
> the minimal one as the default. The rich one is now the only one:
> every segment it adds is already silent when its input is missing, so
> the minimal script was the same file with less to say and a second
> copy of the sandbox-precedence logic to keep correct. Wiring that
> points at `~/.claude/scripts/sandbox-status-line.sh` keeps working —
> re-run the setup skill to pick up the new script at that path.

**Verify.**

```bash
echo '{"model":{"display_name":"Sonnet 4.6"},"workspace":{"current_dir":"'"$PWD"'"}}' \
    | ~/.claude/scripts/sandbox-status-line.sh
```

Expected output, *inside* this repo (its
[`.claude/settings.json`](../../.claude/settings.json) sets
`sandbox.enabled: true`, and assuming `.claude/settings.local.json`
either does not exist or does not override the key): a line opening
with `[sandbox]` in green, then `magpie`, the current branch, the PR
for it if there is one, and `Sonnet 4.6`. From a directory whose
project and user settings files do **not** enable the sandbox (or do
not exist), the line opens with `[NO SANDBOX]` in bold red instead.

**Trade-offs.**

- **Settings-level truth, not session-level truth.** The script
  reads `sandbox.enabled` from the file system. It cannot see CLI
  flags (`--bypass-permissions`, equivalent runtime overrides) —
  those still display as `[sandbox]` even though the running
  session is unprotected. The `/sandbox` slash-command toggle
  *is* reflected, because it persists to project
  `settings.local.json`, which the script reads. Pair the
  indicator with the
  [Sandbox-bypass visibility hook](#sandbox-bypass-visibility-hook)
  so per-call bypass attempts also surface in real time.
- **Schema robustness.** The Claude Code statusLine input JSON
  does not currently expose sandbox state — we read the settings
  files ourselves. If a future Claude Code release adds a sandbox
  field to the statusLine input, the script can be simplified to
  read that field directly. Until then the file-read approach is
  the only option, with the trade-off above.

## Waiting-for-input terminal tint

> **Quality-of-life helper, not a security control.** Unlike the
> rest of this document, this piece protects nothing — it just
> makes the "Claude is blocked on me" state impossible to miss. It
> rides the same user-scope-hook install machinery as the helpers
> above, which is why it lives here, but it is entirely optional
> and off by default.

When you run several agents across tabs, it is easy to leave one
sitting at a permission prompt or a finished turn while you work
elsewhere. The framework ships
[`tools/agent-isolation/claude-term-bg.sh`](../../tools/agent-isolation/claude-term-bg.sh)
to make a **calm baseline the normal state and tint the background
only when Claude genuinely wants you to act** — never while it is
working, and never when it merely *finished* a turn and is idle
until you start the next thing. Those last two look identical at the
`Stop` event, so the model leans on three "Claude is asking you for
something" signals (two exact, one heuristic), wired across six
hooks:

| Moment | Hook → action | Background |
|---|---|---|
| Turn ended on a genuine question/request | `Stop` → `stop` | tinted (muted indigo `#2a1a3a`) |
| Turn ended on a completion ("Done.") | `Stop` → `stop` | calm |
| Structured question posed | `PreToolUse` (matcher `AskUserQuestion`) → `wait` | tinted |
| Blocked on a permission prompt | `Notification` → `notify` | tinted |
| Actively working / you just acted | `PostToolUse` (matcher `*`) → `reset` | calm |
| Plain 60-second idle ping | `Notification` → `notify` (no-op) | unchanged |
| Fresh session, or you submit a reply | `SessionStart` / `UserPromptSubmit` → `reset` | calm |

Four details make the model behave:

- **`Stop` → `stop`** is the only non-exact signal. It reads the
  last assistant text message from the session transcript (the path
  arrives on stdin in the `Stop` payload) and tints only when that
  message ends as a question (`…?`) or with a strong trailing
  request ("want me to", "would you like", "should I", "OK to",
  "your call", …); a statement-shaped completion stays calm. Needs
  `python3`/`python` on `PATH`; if absent, `stop` defaults to calm
  and only the two exact signals tint.
- **`PostToolUse` → `reset`** (not `PreToolUse`) clears the "you
  just acted" tint. `PreToolUse` fires *before* the permission
  prompt is shown, so it cannot clear a tint the prompt itself
  sets; `PostToolUse` fires *after* the tool completes — the moment
  your approval lets work resume — so it is what returns the screen
  to calm. `PreToolUse` is reserved for the `AskUserQuestion` →
  `wait` tint.
- **`SessionStart` → `reset`** clears any tint a *previous* session
  left behind (OSC background changes persist in the terminal
  across processes, so a session closed mid-wait would otherwise
  hand its tint to the next one — making a "fresh" session look
  like it is waiting on you).
- **`Notification` → `notify`** is selective: the same hook fires
  both for permission prompts *and* the plain 60-second idle ping,
  so the script reads the notification payload on stdin and tints
  only for a permission/attention prompt. The idle ping is a
  deliberate **no-op** (not a reset) — otherwise a turn that ended
  on a genuine question, tinted by `stop`, would silently go calm
  after a minute.

**Two mechanics make this work** (both are easy to get wrong):

1. **Hooks have no controlling terminal.** Claude Code spawns hook
   commands detached from the tty, so `/dev/tty` does not resolve
   to your window — a naive `printf '\033]11;…' > /dev/tty` writes
   nowhere. The script walks up the process tree from `$PPID` to
   find the Claude process's pty (e.g. `/dev/ttys003`) and writes
   the escape straight to that device.
2. **Set and reset are not symmetric.** iTerm2 honours OSC 11 (set
   background) but does **not** reliably honour OSC 111
   (reset-to-default) through Claude's fullscreen TUI, so a naive
   reset leaves the tint stuck on. The script resets
   belt-and-braces: it emits both OSC 111 *and* iTerm2's
   proprietary `SetColors=bg=default`. For a guaranteed reset on
   any terminal, set `CLAUDE_RESET_BG` to your normal background
   colour and the script re-applies it via OSC 11 (the path that
   is known to work since the tint itself does).

**Why user-scope.** Same reasoning as the helpers above: you want
the signal in every session on the host, not only tracker
sessions. Install in `~/.claude/settings.json`.

**Install (user-scope).**

```bash
mkdir -p ~/.claude/scripts
install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/claude-term-bg.sh \
    ~/.claude/scripts/claude-term-bg.sh
```

Without the plugin, see [Installing the scripts from a checkout](#installing-the-scripts-from-a-checkout).

Wire it into `~/.claude/settings.json` under six hook events. If
you already have hooks on any of these events, add the command as
an extra entry rather than replacing the existing array. The
`PreToolUse` entry uses the `AskUserQuestion` matcher (not `*`), so
it tints only on a structured question; `PostToolUse` carries the
general `reset`. The `CLAUDE_RESET_BG=#000000` prefix makes the
calm state a deterministic black (recommended — it sidesteps the
OSC-111 reset gap described above); drop it to fall back to
profile-default reset.

```jsonc
{
  "hooks": {
    "Stop": [
      { "hooks": [ { "type": "command", "command": "CLAUDE_RESET_BG=#000000 ~/.claude/scripts/claude-term-bg.sh stop" } ] }
    ],
    "PreToolUse": [
      { "matcher": "AskUserQuestion", "hooks": [ { "type": "command", "command": "~/.claude/scripts/claude-term-bg.sh wait" } ] }
    ],
    "PostToolUse": [
      { "matcher": "*", "hooks": [ { "type": "command", "command": "CLAUDE_RESET_BG=#000000 ~/.claude/scripts/claude-term-bg.sh reset" } ] }
    ],
    "UserPromptSubmit": [
      { "hooks": [ { "type": "command", "command": "CLAUDE_RESET_BG=#000000 ~/.claude/scripts/claude-term-bg.sh reset" } ] }
    ],
    "SessionStart": [
      { "hooks": [ { "type": "command", "command": "CLAUDE_RESET_BG=#000000 ~/.claude/scripts/claude-term-bg.sh reset" } ] }
    ],
    "Notification": [
      { "hooks": [ { "type": "command", "command": "CLAUDE_RESET_BG=#000000 ~/.claude/scripts/claude-term-bg.sh notify" } ] }
    ]
  }
}
```

Override the colours via the environment: `CLAUDE_WAIT_BG`
(default `#2a1a3a`) and `CLAUDE_RESET_BG` (default unset → reset to
the profile default; set to a colour like `#000000` for a
deterministic calm background).

**Verify.** The hooks fire on real events, so the quickest check
is live: start a session, let a turn finish, and confirm the
background tints; then send a reply and confirm it resets. To
sanity-check the script in isolation, run it against your own
terminal device:

```bash
~/.claude/scripts/claude-term-bg.sh wait   # background tints
~/.claude/scripts/claude-term-bg.sh reset  # background restored
```

(Run directly from an interactive shell, the script finds the
shell's pty via `$PPID` and writes there.)

**Trade-offs.**

- **iTerm2-tested, fail-soft elsewhere.** The set path uses OSC 11,
  which most modern terminal emulators support; terminals that
  ignore it simply show no change. The reset path is hardened for
  iTerm2's OSC-111 gap specifically. On a terminal where reset
  misbehaves, set `CLAUDE_RESET_BG` for a deterministic restore.
- **Cosmetic only.** It conveys no sandbox or permission state —
  pair it with the [Sandbox-state status line](#sandbox-state-status-line)
  and [Sandbox-bypass visibility hook](#sandbox-bypass-visibility-hook)
  for the security-relevant signals.

## Hardware security keys — signing and authentication

The secure setup supports — and recommends — keeping the two secrets
git uses in your name on a **hardware security key**: the key that
signs your commits and tags, and the key that authenticates you to
GitHub over ssh. A YubiKey, Nitrokey, or any OpenPGP card holds both;
neither private key ever exists as a file the agent, or anything else
on the host, could read. What the sandbox grants the agent is a
*socket* to the agent — gpg-agent's, so a sandboxed `git commit` can
sign and a sandboxed `git pull` / `git push` can authenticate — and
that grant is exactly why the next step matters.

This part of the setup is **fully optional**. The sandbox, the
permission rules and the hooks stand on their own; a hardware key
adds a physical check on top, for people who want one — and for the
many who already carry one, because their employer issues security
keys for SSO and ssh access, it costs nothing extra: the same key
works here. It fits every transport the framework supports. With an
**https** remote the transport is `gh`'s credential helper and the
key only signs; with an **ssh** remote the key authenticates the
transport as well; and commit signing can be either OpenPGP (the
card's signature slot through gpg) or an **ssh signature made by
the same card** (`gpg.format=ssh`, `ssh-keygen -Y sign` over
gpg-agent's ssh socket), which GitHub verifies from one uploaded
key. The rationale — what the touch adds to the layered defence
and what it does not — is in
[RFC-AI-0002 → Layer 3b](../rfcs/RFC-AI-0002.md#layer-3b--hardware-key-touch-physical-confirmation-of-signatures-and-remote-access).

A key with a **touch policy** will not sign until somebody physically
touches it. That turns every signature into a human-in-the-loop check
that no software gate can fake: a prompt injection that talks the agent
into committing in your name still ends at a key waiting for a finger
that never comes. The touch is the physical form of
[Layer 3 — Forced confirmation](secure-agent-internals.md), and the
[touch overlay](#hardware-key-touch-overlay) below is what makes the
wait visible instead of looking like a hung command.

The touch belongs on the **signature**, not on the ssh transport.
Authenticating to the forge is what every `git fetch`, `git pull` and
`git push` does first, and most of those are reads: a touch on each is
a prompt on a read, which
[PRINCIPLES.md §1](../../PRINCIPLES.md) calls a defect. A push is a
write, but it is already confirmed twice without the key —
`git push` sits in `permissions.ask`, so the agent cannot run one you
did not approve, and every commit it carries was signed with a touch.
A third confirmation for the same push only teaches the hand to touch
without reading. So the recommended split is: touch on signing, no
touch on authentication.

### Configure the key to require a touch

Touch policies are set per slot with
[`ykman`](https://docs.yubico.com/software/yubikey/tools/ykman/) on a
YubiKey (the OpenPGP applet; other cards have their own tool). Read
the current state first:

```sh
ykman openpgp info | grep -A4 'Touch policies'
#   Signature key:      Off
#   Decryption key:     Off
#   Authentication key: Off
#   Attestation key:    Off
```

Then set the slot that signs — `sig`, for commits and tags — to
`cached`, and leave the slot ssh authenticates with — `aut` — at `off`.
`ykman` asks for the key's admin PIN:

```sh
ykman openpgp keys set-touch sig cached
ykman openpgp keys set-touch aut off     # only if it is not Off already
ykman openpgp info | grep -A4 'Touch policies'
#   Signature key:      Cached
#   Authentication key: Off
```

`cached` is the policy to want on `sig`, not `on`: a touch is required,
and then **honoured for 15 seconds** on that slot. One touch covers a
rebase that replays a dozen commits, or a `git commit` followed by a
`git tag -s`. `on` asks for every single signature, which in an agent
session means a touch every few seconds and a hand that stops reading
what it is approving. The cache is a property of the key itself, not of
any software on the host, so it needs no agent configuration and cannot
be extended by one.

**Signing with `gpg.format=ssh` changes which slot signs.** An ssh
signature is made by the key `ssh-add -L` lists — the card's `aut`
slot — so with that format `aut` is the signing slot and must stay
`cached`; `sig` then signs nothing and its policy does not matter. The
price is a touch on every ssh transport as well, since one slot now
does both jobs and the card cannot tell a signature from a login. To
keep the touch on signatures only, sign with OpenPGP (`gpg.format
openpgp`, the `sig` slot) and leave `aut` at `off`, or reach the forge
over an **https** remote, where the transport never asks the key at
all.

Two policies to avoid: `fixed` and `cached-fixed` behave the same but
cannot be turned off again without deleting the private key — fine on
a key you will never repurpose, a trap otherwise. And the attestation
slot's policy is irreversible in every form; leave it alone.

### Point git and ssh at the key

Signing and authentication both go through gpg-agent, which serves
the OpenPGP card to ssh as well when told to:

```sh
# ~/.gnupg/gpg-agent.conf
enable-ssh-support

# shell rc — gpg-agent's ssh socket replaces the system ssh-agent
export SSH_AUTH_SOCK="$(gpgconf --list-dirs agent-ssh-socket)"
gpgconf --launch gpg-agent
```

```sh
ssh-add -L          # the authentication key's public half, as ssh sees it
```

Add that public key to your GitHub account as an *Authentication
key* (ssh transport). For OpenPGP signing — the recommended form, which
keeps the touch on the `sig` slot — upload the card's public OpenPGP key
as a *GPG key* and tell git to sign with it:

```sh
git config --global gpg.format openpgp
git config --global user.signingkey <key id>   # gpg --list-secret-keys
git config --global commit.gpgsign true
git config --global tag.gpgSign true
```

To sign with ssh instead, add the same `ssh-add -L` key a second time,
as a *Signing key*, and point git at it — accepting, per the section
above, that the `aut` slot then signs and needs the touch:

```sh
ssh-add -L > ~/.ssh/id_yubikey.pub
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_yubikey.pub
git config --global commit.gpgsign true
git config --global tag.gpgSign true
```

(The ssh form serves both purposes from one key and one kind of
upload; the OpenPGP form is the one that lets the transport run without
a touch.)

Under the sandbox, two grants make this reachable from an agent
session, and the install skill proposes both:

- `sandbox.network.allowUnixSockets` names gpg-agent's ssh socket
  (`gpgconf --list-dirs agent-ssh-socket`, absolute path) — without it
  signing and ssh transport report the agent as unreachable, per
  [`sandbox-troubleshooting.md` → SSH agent / Yubikey appears unreachable](sandbox-troubleshooting.md#ssh-agent--yubikey-appears-unreachable-from-inside-the-sandbox);
- `sandbox.filesystem.allowRead` names the one public-key file git
  hands to `ssh-keygen`, since the sandbox denies the rest of `~/.ssh/`,
  per
  [`sandbox-troubleshooting.md` → Signed commit fails before any touch when git signs with ssh](sandbox-troubleshooting.md#signed-commit-fails-before-any-touch-when-git-signs-with-ssh).

With both in place every `git commit` and `git tag -s` the agent runs
stops at the key until you touch it — once per 15-second burst — and
the overlay below tells you when it is waiting. `git fetch`, `git pull`
and `git push` go through without a touch, unless `aut` carries a
policy (as it must with `gpg.format=ssh`).

### Choose where the touch goes

The signing format decides which slot signs;
the touch policies decide which operations wait for your finger.
The combinations that make sense:

| Setup | `gpg.format` | `sig` | `aut` | Touch on |
|---|---|---|---|---|
| Touch on signing (recommended) | `openpgp` | `cached` | `off` | every commit, tag and rebase burst |
| Touch on signing, ssh signatures | `ssh` | any | `cached` | every signature **and** every ssh fetch, pull and push |
| Touch on push only | `openpgp` | `off` | `cached`, with an https fetch URL | every push over ssh |
| Transport only, no signing | — (`commit.gpgsign false`) | any | `cached`, with an https fetch URL | every push over ssh |

**Touch on push only** moves the one human check from each signature to the moment the work leaves the machine:
commits are signed without a touch, and a push waits for one.
It trades the per-commit check for fewer touches, so it is the operator's choice, not the recommendation:
a commit made in your name by a prompt-injected agent is signed without you,
and only the push stops it.
Set the signature slot off and the authentication slot to `cached`, sign with OpenPGP,
and fetch over https so reads never ask the key:

```sh
ykman openpgp keys set-touch sig off
ykman openpgp keys set-touch aut cached
git config --global gpg.format openpgp
git config --global user.signingkey <key id>!    # the signing subkey, from gpg --list-secret-keys
git config --global --unset gpg.ssh.program      # only if you signed with ssh before
# per repository: read over https, write over ssh
git remote set-url origin https://github.com/<owner>/<repo>.git
git remote set-url --push origin git@github.com:<owner>/<repo>.git
```

Two caveats.
The touch gates only pushes that go over ssh:
an https push authenticated by a stored credential (`gh auth setup-git`, a credential helper with a token that can write) never reaches the key,
so for the touch to gate every push, the https credential has to be read-only or absent.
And the `!` after the key id pins git to that exact subkey, so gpg cannot pick another one, such as a software key with the same user ID.

**Switching between the formats** is a git configuration change and a matching upload on the forge, nothing else:
both keys live on the same card.
To OpenPGP: upload the card's public key (`gpg --armor --export <key id>`) as a *GPG key*,
then set `gpg.format openpgp` and `user.signingkey <key id>!` as above.
To ssh: upload the `ssh-add -L` key as a *Signing key*, then set `gpg.format ssh` and `user.signingkey` to the public-key file.
Re-check the touch policies after a switch, since the signing slot moved;
commits signed before the switch keep verifying as long as the old key stays on your forge account.

**The overlay follows the setup.**
It reads `gpg.format`, `user.signingkey` and the `commit.gpgsign` / `tag.gpgsign` settings of the repository a command runs in,
and the touch policy of each slot from the card,
and watches only the operations that reach a slot that asks for a touch:
with the recommended setup a commit raises it and a push does not;
with touch on push only, the reverse;
in a repository that does not sign, a commit never raises it.
A FIDO2 (`sk-`) signing key asks for a touch on every signature, so its signatures are always watched.

### Agent side: never blind-run a signing commit

The rule the repository-wide [`AGENTS.md`](../../AGENTS.md#commit-and-pr-conventions) points to before an agent runs a signing git operation.

- **Never blind-run a signing commit against a hardware key.** When
  `commit.gpgsign` is true and the signing key lives on a token (YubiKey,
  Nitrokey, any OpenPGP card), `git commit` blocks on a pinentry prompt.
  A GUI pinentry (`pinentry-gnome3`, `pinentry-qt`) pops a dialog on the
  operator's desktop that the agent cannot see and the operator is not
  watching; a TTY pinentry tries to write to the terminal the agent's tool
  call owns. Either way the call sits until `gpg: signing failed: Timeout`
  and **no commit is created** — a silent-looking failure that costs a
  couple of minutes per attempt and leaves the tree mid-operation.

  Probe the agent's cache *before* committing. `cached=1` means the
  commit will not prompt; `cached=-` means it will:

  ```bash
  grip=$(gpg --list-secret-keys --with-colons --with-keygrip \
           "$(git config --get user.signingkey)" \
         | awk -F: '/^ssb/{s=($12 ~ /s/)} /^grp/{if(s){print $10; exit}}')
  gpg-connect-agent "keyinfo $grip" /bye \
    | awk '$1=="S"{print "type="$4" cached="$7}'
  ```

  `type=T` is a token-backed key; `type=D` is an on-disk key, which
  prompts for a passphrase rather than a touch but blocks the same way.

  `cached` reports the **PIN** cache, which is not the same thing as the
  key's *touch policy*. A token whose signature slot is set to `on` or
  `cached` (`ykman openpgp info`) needs a physical touch per signature,
  and gpg raises no prompt at all for it — so `cached=1` still blocks,
  silently, once the touch has expired. The probe cannot see that;
  `tools/agent-isolation/gpg-touch-overlay.sh` covers it from the other
  side by putting a window on screen while gpg waits — from a hook
  around the agent's git commands, and as git's own signing program
  and ssh command (`gpg.ssh.program` / `gpg.program`,
  `core.sshCommand`) for the ones the operator runs by hand.
  The overlay watches only an operation that reaches a slot with a
  touch policy, per
  [Choose where the touch goes](#choose-where-the-touch-goes),
  so a key whose policies are all `off` never raises it.
  On `cached=-`, surface a dialogue naming the key and telling the
  operator to expect the prompt, or hand them the `git commit` line to run
  in their own terminal — do not run it and hope. On `cached=1`, commit
  without interrupting them. Re-probe rather than assuming warmth
  persists: the default `default-cache-ttl` is 600s idle.

  The same applies to any `git rebase`, `git cherry-pick`, `git tag -s`, or
  `--amend` that produces a signed object. Release-artefact signing is
  already covered by a stronger rule — `release-rc-cut` never invokes `gpg`
  at all, it emits the commands for the release manager to run.

## Hardware-key touch overlay

**Linux/X11.** A signing key on a YubiKey, Nitrokey, or any OpenPGP
card can carry a *touch policy* on its signature slot. With
`on` or `cached`, the key will not sign until somebody physically
touches it.

gpg surfaces the PIN and the touch very differently. The PIN gets a
pinentry window. The touch gets **nothing at all** — gpg simply blocks.
From the outside there is no way to tell a key waiting to be touched
from a hung command, so the commit sits until somebody happens to touch
the key or gpg gives up with `gpg: signing failed: Timeout`, leaving no
commit behind.

Check whether this applies to you:

```bash
ykman openpgp info | grep -A2 'Touch policies'
#   Signature key:      Cached      <- needs a touch; this hook helps
#   Signature key:      Off         <- never waits for a touch; skip this
```

It applies just as much with `git config gpg.format ssh`, where the
signature is made by `ssh-keygen -Y sign` over gpg-agent's ssh socket
rather than by gpg. The same key waits for the same touch, so the
watcher looks for either command. Under the sandbox that setup needs
one more `allowRead` entry — the public key file git hands to
`ssh-keygen` — or the commit fails before the key is ever asked for a
touch; see
[`sandbox-troubleshooting.md` → Signed commit fails before any touch when git signs with ssh](sandbox-troubleshooting.md#signed-commit-fails-before-any-touch-when-git-signs-with-ssh).

The key's *authentication* slot can carry a touch policy of its own
(`ykman openpgp info` lists it under the same heading). The recommended
setup leaves it `Off`, but with `gpg.format=ssh` it has to be on, and
then every ssh transport — `git pull`, `git fetch`, `git push`, `git clone` against
an ssh remote — waits for a touch before a byte moves. The hook arms for
those commands too, and looks for the wait somewhere other than a
process name: the ssh git spawns looks the same blocked on the key as
it does busy transferring for a minute, so matching on it would put the
window up for every long fetch. What only the wait has is an open
connection to the agent's socket — ssh opens one, asks, and closes it as
soon as the answer is back — so the watcher counts the agent's
connections against the number it saw when the command started.

The hook arms only for an operation that reaches a slot with a touch policy, and nothing otherwise: no watcher, no window.
Which slot an operation reaches comes from the repository it runs in:
an OpenPGP signature uses `sig`;
an ssh signature (`gpg.format=ssh`) and every ssh connection to a remote use `aut`;
a FIDO2 (`sk-`) signing key always asks;
and a commit, rebase or merge in a repository that does not sign (`commit.gpgsign` unset or false, no `-S`) reaches no slot at all.
So with touch on signing only a push arms nothing, and with touch on push only a commit arms nothing
([Choose where the touch goes](#choose-where-the-touch-goes)).
It reads the two policies from `gpg --card-status --with-colons` (the `uif:` record, `0` for off) before the command runs, not from `ykman`, which needs PC/SC and competes with scdaemon for the card.
`Cached` counts as a touch policy like `On`, because the first signature of each burst still waits.
An `On` is kept for ten minutes, per slot.
An `Off` is asked again every time, so turning touch on with `ykman openpgp keys set-touch` counts from the next command: a stale `Off` would leave a signature waiting for a touch with nothing on screen.
To pick up touch being turned off at once, delete the cached answer, `touch-policy` in the overlay's runtime directory (`$XDG_RUNTIME_DIR/magpie-gpg-touch/`, else `~/.cache/magpie-gpg-touch/`).
No card, no gpg, or a token whose listing has no `uif:` record means the policy is unknown, and an unknown policy keeps the window.

This is the operator-facing half of the hardware-key rule in
[*Agent side: never blind-run a signing commit*](#agent-side-never-blind-run-a-signing-commit) above. That rule
has the agent probe gpg-agent's cache and warn **before** committing.
The probe reads `keyinfo`, which reports the **PIN** cache only — a key
whose PIN is warm but whose touch has expired reports `cached=1` and
still blocks, with no prompt of any kind. The two fit together: the
probe catches the prompt you would not see, and this catches the touch
that never prompts.

`gpg-touch-overlay.sh` puts a window on screen for the touch, the way
pinentry does for the PIN: the desktop dims and a pulsing contact ring
says which key is waiting. It closes itself the moment the touch lands.

The window also says **what** the touch is for, in words, and the directory it happens in:

```text
                     Touch your security key
             Your security key is waiting for a touch

        Sign commit “Fix the parser” on fix/parser in magpie
                     in ~/code/magpie.fix-parser
```

A push reads `Push fix/parser to origin (github.com:apache/magpie)` in the same place.

It names the operation, never the command line.
What an agent runs is rarely a bare `git commit`:
it is a `cd` chain, a commit message in a heredoc, a pipe into `tail`, or a vetted operation behind a launcher path,
and none of that says which commit is being signed or where a push goes.
[`gpg-touch-overlay-describe.py`](../../tools/agent-isolation/gpg-touch-overlay-describe.py) reads the command
(git, the vetted git operations, `gh`, ssh, scp and rsync)
and the repository it runs in, and says:
which commit, by its subject, on which branch, in which repository (a linked worktree is named by its main repository);
what is pushed, to which remote, and the host and path that remote points at;
a force-push or a branch deletion as such;
a vetted push to a pull request by the pull request's number.
When git hands the signer the commit or tag itself, the signing wrapper records its subject or tag name too,
so a rebase or an amend that names no commit on its command line still shows the one being signed.
An operation it does not recognise shows a generic line rather than the command.

That is the difference between a prompt you can answer and one you have
to go and investigate. An agent session and a terminal can both be
waiting on the same key, several worktrees of the same repository look
alike from the outside, and a touch given to the wrong one is not
recoverable — the key fires its OTP slot into whatever has focus. The
command and directory come from the hook payload of the command about to run
(`arm`), or from the wrapper's own `$PWD` and argv when git calls it
directly (`wrap`), and each command keeps its own.
While several commands of one session are armed at once,
the wrapper cannot tell which of them is signing,
so the window describes the command without the commit's subject.

A password embedded in a URL — `git push https://user:token@host/repo`
— is masked to `user:***@` before it is recorded, and a remote is shown as host and path, without its user part. A commit subject is
shown as written: this is a full-screen window raised at an unpredictable
moment, so treat what it shows as visible to anyone who can see the
screen.

### Install (user-scope)

```sh
mkdir -p ~/.claude/scripts
install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/gpg-touch-overlay.sh \
   ~/.claude/magpie/security-tools/agent-isolation/gpg-touch-overlay-window.py \
   ~/.claude/magpie/security-tools/agent-isolation/gpg-touch-overlay-window-macos.py \
   ~/.claude/magpie/security-tools/agent-isolation/gpg-touch-overlay-describe.py \
   ~/.claude/scripts/
```

Without the plugin, see [Installing the scripts from a checkout](#installing-the-scripts-from-a-checkout).

All the files go in the same directory — the shell script finds the window
next to itself, and the window finds the describer that words what the
touch is for. Then wire the two modes into `~/.claude/settings.json`,
in the `Bash` matcher groups you already have:

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash",
        "hooks": [
          { "type": "command", "command": "~/.claude/scripts/gpg-touch-overlay.sh arm" }
        ] }
    ],
    "PostToolUse": [
      { "matcher": "Bash",
        "hooks": [
          { "type": "command", "command": "~/.claude/scripts/gpg-touch-overlay.sh disarm" }
        ] }
    ],
    "PermissionDenied": [
      { "matcher": "Bash",
        "hooks": [
          { "type": "command", "command": "~/.claude/scripts/gpg-touch-overlay.sh disarm" }
        ] }
    ],
    "PostToolUseFailure": [
      { "matcher": "Bash",
        "hooks": [
          { "type": "command", "command": "~/.claude/scripts/gpg-touch-overlay.sh disarm" }
        ] }
    ]
  }
}
```

**Disarm is wired to three events, not one.**
`PreToolUse` fires *before* the permission prompt, so a command that is then refused has already armed a watcher that `PostToolUse` will never tear down.
Left alone it lives until `MAX_WAIT` — ten minutes — and because `signing_in_flight` is a machine-wide `pgrep` for `gpg` / `ssh-keygen` rather than something scoped to the armed context, any unrelated signature inside that window raises the window with nothing of the operator's pending.
The touch that follows lands while no signature waits, which fires the key's OTP slot and types `cccc…` into whatever has focus.
`PostToolUseFailure` fires when a Bash call fails, and `PermissionDenied` when auto mode refuses one; `disarm` is idempotent and exits 0 with nothing armed, so the extra calls cost nothing.
Each of them takes down the watcher of the command it names (`tool_use_id`) and no other, so a command that ends leaves a parallel one that is still waiting for its touch watched.

**A command in the background stays watched for two minutes.**
Claude Code fires `PostToolUse` as such a command launches, and no hook when it ends.
`disarm` recognises it by the `backgroundTaskId` in the payload and leaves the watcher to end by itself, never while something still waits on the key.
A touch asked for later than that, such as a commit whose hooks run for minutes, has no window: run it in the foreground.
Within the two minutes an unrelated signature can raise the window too, so read what it says before touching.

**A refused command ends its own watch.**
No event fires when another `PreToolUse` hook blocks the call or the operator rejects it at the prompt.
For those the watcher looks for the call's error result in the session transcript, about once a second, and ends itself when it finds one.
The transcript's format is not documented by Claude Code: if it changes, such a watcher lasts until `MAX_WAIT` again.

On Linux this needs `python3` with PyGObject for the dimmed overlay;
where that is missing it falls back to a `zenity` dialog. On macOS it
needs a `python3` with Tk 8.6 or newer — a uv-managed python or
Homebrew's `python-tk` has one, while the python in the Command Line
Tools carries Apple's Tk 8.5, which starts and then draws nothing for
the overlay. The hook probes each candidate by its resolved path and
settles on the first that actually starts a current Tk before it
promises a window; the resolved path matters because Tcl finds its own
library relative to the executable and does not follow the `python3`
symlink uv or pyenv puts on PATH. `pgrep` is
the only other requirement, and `perl` on macOS, which has no
`setsid(1)`; both are part of the base system there.

### Verify

With the PIN already cached — so the next signature needs the touch and
nothing else — start a signature and leave it waiting:

```sh
echo probe | gpg --status-fd=2 -bsau "$(git config --get user.signingkey)" >/dev/null &
sleep 3 && pgrep -x zenity >/dev/null || pgrep -f gpg-touch-overlay-window >/dev/null \
  && echo "overlay is up"
pkill -x gpg
```

With `gpg.format=ssh`, sign with the key git would use instead:

```sh
ssh-keygen -Y sign -f "$(git config --get user.signingkey)" -n git /etc/hostname &
```

For the transport touch — only when the authentication slot carries a
touch policy, as with `gpg.format=ssh` — authenticate to the remote without transferring anything:

```sh
ssh -T git@github.com &
```

The window should appear about a second and a half in, and disappear
when the signing process ends. The watcher itself stays until the
hook's `disarm`, so a second signature in the same command — a rebase
replaying several commits, a real signature after a hook ran something
that merely looked like one — raises the window again. `MAGPIE_GPG_TOUCH_DEBUG=1` makes the
watcher log to `$XDG_RUNTIME_DIR/magpie-gpg-touch/watcher.log`
(`~/.cache/magpie-gpg-touch/` on macOS, which sets no
`XDG_RUNTIME_DIR`; `$XDG_CACHE_HOME` is honoured when set).
The variable is the only switch.
The watcher the *hook* spawns runs with the harness's own environment and takes no variable from your terminal,
so to get a log out of it, set the variable where the harness's environment is configured
(for Claude Code, the `env` block of `settings.json`) and start a new session.
The log records a fixed list of environment variables: the display and session ones the window depends on,
and `CLAUDECODE`, `CLAUDE_CODE_SESSION_ID` and `CLAUDE_SESSION_ID`.
For a full trace of one run, start the script with `bash -x` from a terminal.

The script takes the commands it runs itself (`jq`, `git`, `gpg`, `perl` and the like) only from the system directories, Homebrew's and NixOS's, whatever `PATH` the session has, as the other hooks do.
With `jq` installed anywhere else, the hook arms nothing.
Without `perl`, the window does not name the commit that gpg signs, and there is no debug log.
The hook also needs `perl` where `dd`, `ln` and `mv` are not the GNU ones, as on Alpine.
Right after an upgrade, a watcher still running from the old version and a new one may each show a window for the same touch.

### From your own terminal — git's program config

The hook sees only the git commands the agent runs.
A commit or push you make yourself, in a terminal or an IDE, goes through the same key and waits for the same touch — with nothing on screen, unless an agent command happened to be armed at that moment.

No git *hook* sits at the right point for that.
`commit-msg` and `post-commit` bracket the signature for `git commit` alone: `git tag -s` runs no hook, and a rebase re-signs every replayed commit with no hook between them.
`pre-push` runs *after* ssh has connected and authenticated, so the transport touch is over before it fires.
What does sit at the right point is git's own choice of program — the one it signs with (`gpg.ssh.program`, or `gpg.program` for OpenPGP) and the one it opens ssh remotes with (`core.sshCommand`).
The script's `wrap` mode finds that program on your own `PATH` and runs it with a watcher alive for exactly as long as it runs:

```sh
ln -s gpg-touch-overlay.sh ~/.claude/scripts/gpg-touch-wrap-ssh-keygen
git config --global gpg.ssh.program "$HOME/.claude/scripts/gpg-touch-wrap-ssh-keygen"
git config --global core.sshCommand "$HOME/.claude/scripts/gpg-touch-overlay.sh wrap ssh"
```

(With OpenPGP signing, the symlink is `gpg-touch-wrap-gpg` and the setting is `gpg.program`.)

The symlink is there because git execs `gpg.ssh.program` as one path, not through a shell — a value of `… wrap ssh-keygen` is looked up as a program of that whole name — so the script reads the program to wrap from its own name when that name is `gpg-touch-wrap-<program>`.
`core.sshCommand` is shell-split and takes the plain form.

What this covers, and what it costs:

- Every signature — a commit, a tag, each commit a rebase replays — and every ssh transport, from any terminal, IDE or agent, with the same window after the same grace.
- Verify-only calls pass straight through: `git log --show-signature` runs `ssh-keygen -Y verify` once per commit, and none of those gets a watcher or a display probe.
- With OpenPGP, `git log --show-signature` and `git verify-commit` also work inside the sandbox. gpg opens `~/.gnupg/trustdb.gpg` for writing even to check a signature, which the sandbox refuses, so the wrapper gives that one call a temporary copy. The file itself stays read-only: an agent that could write it could mark any key as trusted.
- The toolkit probe runs once per signature or ssh connection, about a third of a second.
- One signature, one window. Inside an agent session (Claude Code marks its Bash with `CLAUDECODE=1`) the wrapper only runs the program: the hook armed a watcher outside the sandbox before the command started, and that one shows the window for the agent's commits. Outside a session the wrapper starts a watcher of its own. Every signing context — each command an agent session runs, each wrapped git — owns the watcher it started and can tear down no other, so two sessions signing at once, or a terminal commit beside one, cannot blind each other. What they share is the window, leased by whichever watcher reaches it first, so one touch still draws exactly one. So the hook stays necessary for the agent's own git commands, and the wrapper never doubles it.
The shim directory below does not double it either: the lookup that finds the real program skips every `PATH` entry resolving back to this script, so a wrapped git reaches `/usr/bin/ssh` and not the shim.

**Under the sandbox this needs one more grant.** Global git config is read by the git the agent runs too, and the sandbox denies reads under `~/.claude/` wholesale — so without it every sandboxed `git commit` fails at once with `fatal: cannot exec '…/gpg-touch-wrap-ssh-keygen': Operation not permitted`, before the key is asked for anything.
Allow the two wrapper files, and nothing wider:

```json
{
  "sandbox": {
    "filesystem": {
      "allowRead": [
        "~/.claude/scripts/gpg-touch-overlay.sh",
        "~/.claude/scripts/gpg-touch-wrap-ssh-keygen"
      ]
    }
  }
}
```

If those two entries are symlinks into your sync repository (the layout [Syncing user-scope config across machines](#syncing-user-scope-config-across-machines) recommends), grant the real files too — `readlink -f` prints them — because the sandbox checks the resolved path.
The install skill proposes it with the other two grants; the failure mode and its rationale are catalogued in
[`sandbox-troubleshooting.md` → Signed commit fails with "cannot exec" of the touch-overlay wrapper](sandbox-troubleshooting.md#signed-commit-fails-with-cannot-exec-of-the-touch-overlay-wrapper).

To undo it: `git config --global --unset gpg.ssh.program` and `git config --global --unset core.sshCommand`.

### Beyond git — ssh, scp, sftp and rsync you type yourself

Git can be told which program to call.
A bare `ssh` cannot: nothing sits between the word you type and `/usr/bin/ssh` except `PATH`.
So an `ssh host`, an `scp`, an `sftp` or an `rsync -e ssh` run straight from a terminal asks the key for its authentication touch with nothing on screen — the same silence `core.sshCommand` removed for git.

A shim directory early on `PATH` closes that gap.
It holds symlinks named for the programs themselves, all pointing at the same script:

```sh
mkdir -p ~/.claude/scripts/shims
for p in ssh scp sftp rsync; do
  ln -sfn ~/.claude/scripts/gpg-touch-overlay.sh ~/.claude/scripts/shims/"$p"
done
```

Then put that directory ahead of the real ones, in the rc your shells read:

```sh
export PATH="$HOME/.claude/scripts/shims:$PATH"
```

The script answers to a key command's own name the way it already answers to `gpg-touch-wrap-<program>`, and finds the real program behind itself: the lookup walks every `PATH` match and skips the one that resolves back to the script.
Only the commands that can reach the key dispatch this way, so a symlink named anything else is refused rather than silently exec'd.
When the lookup finds nothing but the script, it exits 127 and says so — it never falls back to the bare name, which on a `PATH` holding the shim would re-exec the script forever, with the terminal hung and nothing on screen to say why.

What it costs, and what it does not double:

- Nothing extra under the sandbox. The shims resolve to `gpg-touch-overlay.sh`, which the grant above already allows, and the sandbox checks the resolved path.
- No second window when git is wrapped too, per the self-skip described above: one connection, one wrapper.
- Nothing at all inside an agent session — `CLAUDECODE=1` makes the wrapper stand aside, because the hook armed a watcher for the whole command before it started.
- A wider reach than a shell alias, deliberately. A `PATH` entry is seen by scripts and Makefiles, which is where an unattended `rsync` would otherwise block with no window. It is seen by everything else you run as well, which is the trade.

To undo it: drop the `PATH` line and delete the directory.

### Exact detection — scdaemon's request log

By default the watcher infers a touch from what it can see: one of your `gpg` or `ssh-keygen` processes whose command line signs, or a new connection to the ssh agent, blocked past a short delay.
That is a guess, and it guesses wrong when a look-alike runs — another session's ssh connection, or a test suite's fake signer.

The card itself has the exact answer, and scdaemon writes it down when asked to.
Every operation that can wait for a touch reaches the card as a scdaemon request — `PKSIGN` for a signature, `PKAUTH` for an ssh login, `PKDECRYPT` for a decryption — and the request stays open until the card answers.
A request the card has held past the delay, with its PIN already given, is a touch the key is waiting for; nothing else is.
With the log on, the watcher reads it and ignores processes and sockets entirely.

It is opt-in, because it is your scdaemon configuration. Add two lines to `~/.gnupg/scdaemon.conf`:

```text
log-file /Users/<you>/.gnupg/scdaemon.log
debug ipc
```

Give the log an absolute path, then restart scdaemon so it reads them: `gpgconf --kill scdaemon` (the agent starts it again on the next card operation).

- **What the log holds.** Each request and reply line between gpg-agent and scdaemon. The PIN travels as confidential data and is logged as `[Confidential data not shown]`; check your own log once after a signature to confirm it. Do not use `debug cardio`, or the `expert` or `guru` levels: they log the card's own traffic as well, and the watcher does not need it.
- **It is checked, not trusted.** At the start of every watch the watcher asks scdaemon for its pid, a question that touches no card, and uses the log only if that question shows up in it. A scdaemon still running on its old settings writes nothing, so the watcher falls back to the inference above rather than hiding every touch behind no window.
- **It grows.** A few lines per card operation. Rotate or truncate it when you like; the watcher starts over on a log that got shorter.

To undo it: remove the two lines and run `gpgconf --kill scdaemon`.

### Trade-offs

- **Placement is X11's to give.** On Linux the overlay places and stacks
  itself with EWMH hints. Under Wayland it still draws, but the
  compositor decides where it lands.
- **One display on macOS.** Aqua Tk reports a single screen geometry, so
  the overlay covers the main display rather than every monitor the way
  the GTK version does. It is a borderless window rather than a native
  fullscreen one on purpose: fullscreen would move macOS to a new Space
  and pull the terminal you are watching off screen.
- **Nothing is shown while pinentry is up.** Two dialogs competing for
  focus would make the PIN impossible to type, so the overlay waits for
  pinentry to go away.
- **Nothing is shown for a fast signature.** A still-warm touch signs in
  well under a second; the overlay only appears once gpg has blocked
  longer than that, so ordinary commits stay silent.
- **The window is dismissible.** Esc or a click closes it. The key still
  has to be touched for the commit to go through, so trapping the screen
  would buy nothing.
- **It takes the keyboard on macOS.** A touch that lands before the key
  is asking for one fires the key's OTP slot, which types a burst of
  characters and a Return into whatever has focus. While the overlay is
  up that is the overlay, which ignores them, rather than the browser or
  editor that happened to be in front.
- **It watches the whole host, not just the agent.** The watcher keys off
  any signing `gpg` or `ssh-keygen` process of yours and any connection
  to the ssh agent that stays open (or, with
  [scdaemon's request log](#exact-detection--scdaemons-request-log), any
  request your card holds), so while an agent command has it armed, a
  commit — or an ssh login — you make yourself in another terminal raises
  the window too. For the rest of the time, the
  [program config above](#from-your-own-terminal--gits-program-config)
  is what covers your own git commands.

## Container gateway

Sandboxed Bash subprocesses cannot reach a container runtime's daemon socket directly: the daemon is root-equivalent over whatever it mounts, so allowing that socket in `sandbox.network.allowUnixSockets` would hand the agent unrestricted host access.
The [container gateway](../../tools/container-gateway/README.md) is a per-project policy proxy that sits in front of the real `podman` / `docker` daemon socket, runs **outside** the sandbox where it can hold that connection, and exposes two policy-checked sockets of its own for the sandboxed CLI to talk to instead.
Every request the gateway forwards is filtered to this project's own resources and stripped of anything that would turn a container into host access.
The full refusal table is in the tool's README.
This is the same *socket gateways* layer [RFC-AI-0004](../rfcs/RFC-AI-0004.md) Principle 2 names alongside the [egress gateway](../../tools/egress-gateway/tool.md), and the container gateway hands that egress gateway to every container it starts as its HTTP proxy, so container traffic is bound by the same host allow-list as the sandboxed shell.

### Why install it

- **Containers only.**
  The agent reaches the daemon exclusively through the API surface the gateway forwards, and every request shape that would turn a container into host access is stripped or refused.
- **This project's containers only.**
  Every resource the gateway creates is labelled with the project slug, and every read or act call is filtered to that label, so two projects sharing one daemon see disjoint worlds.
- **Same egress policy as the shell.**
  Containers get the egress gateway as their HTTP proxy, so tools inside them that honour proxy variables are bound by the gateway's host allow-list.

### Install (user-scope)

```bash
mkdir -p ~/.claude/scripts
# Always a plain copy, never a symlink into a sync repo: the managed-settings dispatcher
# refuses links. `rm` first, so that an existing link goes.
rm -f ~/.claude/scripts/container-gateway-hook.sh
install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/container-gateway-hook.sh ~/.claude/scripts/
mkdir -p ~/.claude/scripts/container-gateway/src
rm -rf ~/.claude/scripts/container-gateway/src/container_gateway
cp -R ~/.claude/magpie/security-tools/container-gateway/src/container_gateway \
    ~/.claude/scripts/container-gateway/src/container_gateway
# The managed-settings dispatcher runs the hook only when you alone can write it and
# the directories holding it; a umask of 0002 would leave them group-writable.
chmod go-w ~ ~/.claude ~/.claude/scripts ~/.claude/scripts/container-gateway-hook.sh
```

Without the plugin, install both through `verified-copy.sh`, the second with the path
`tools/container-gateway/src/container_gateway`: see [Installing the scripts from a checkout](#installing-the-scripts-from-a-checkout).

The hook executes only code from a location the operator installed or
pinned, never from the repository being opened, so the second copy is
not optional: without it the hook finds no source at session start and
is a silent no-op — it never fails the session, it simply never starts
the gateway.
A framework contributor re-copies the package after changing it: the hook
refuses a source under any sandbox-writable directory, so neither
`MAGPIE_CONTAINER_GATEWAY_SRC=tools/container-gateway/src` pointing into
this checkout nor an `.apache-magpie/` snapshot is used — the project root is
always writable from the sandbox, and the hook runs outside it.

The hook also never takes `python3` from `PATH`, which project settings can
set. It runs the first Python 3.14+ outside every writable directory among
`/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin` and uv's managed
interpreters under `~/.local/share/uv/python`, by its real path with `-I -S`.
The uv interpreters count only while `~/.local/share/uv` is read-only to the
sandbox, as the reference settings keep it; a write grant over it in any
scope makes the hook skip them. Where none qualifies, write the absolute path
of one that does to `~/.claude/scripts/container-gateway/python`; until then
the hook logs one line and does not start the gateway.

In a linked worktree the hook also counts the main checkout's settings. It
records which main checkout it confirmed the first time, under
`~/.claude/magpie-gateway/worktrees/`, because the worktree's `.git` file is
sandbox-writable; a later session that derives a different one is refused
until you delete that record (the log line names it).

Wire it **by its absolute path** (your real home, `/home/<you>` on Linux). A `~` in a hook command is expanded from `$HOME` by the launching shell, and a session environment that redirects `$HOME` would run another script. Because that path is per-machine, it does not belong in a `~/.claude/settings.json` that is [synced across machines](#syncing-user-scope-config-across-machines): a `/Users/<you>/...` path synced to a Linux box points at nothing, and the gateway never starts there.

Put the hooks in a **managed-settings drop-in** on each machine: `/Library/Application Support/ClaudeCode/managed-settings.d/50-magpie-container-gateway.json` on macOS, `/etc/claude-code/managed-settings.d/50-magpie-container-gateway.json` on Linux. Claude Code merges every `*.json` file in that directory into its managed settings, and managed hooks run alongside your user and project hooks. The file is per machine, never synced, and root-owned, so no sandboxed command can rewrite it.

Managed settings apply to **every account** on the machine, so the drop-in never names your script: another account starting Claude Code would run code you can rewrite. It runs a root-owned dispatcher instead (`tools/agent-isolation/container-gateway-dispatch.sh`), installed as `<managed-settings dir>/magpie/container-gateway-dispatch`: `/Library/Application Support/ClaudeCode/magpie/container-gateway-dispatch` on macOS, `/etc/claude-code/magpie/container-gateway-dispatch` on Linux. That directory's ancestors must already be root-owned for managed settings to mean anything, so no other account can swap the dispatcher; a location such as `/usr/local`, which Homebrew makes user-writable, would let it. The dispatcher takes the invoking account's home from the account database, not `$HOME`, and runs that account's own `~/.claude/scripts/container-gateway-hook.sh` only when the script, `~/.claude/scripts` and `~/.claude` are owned by that account, are not symlinks and are not group- or world-writable; otherwise it does nothing. Installing the two files needs `sudo` once per machine.

An organization that deploys Claude Code policy through MDM or server-managed settings may rank that source above the file-based one, and Claude Code then ignores `managed-settings.d/`. Ask that policy's owner to add the three hooks, or register them in your own unsynced `~/.claude/settings.json`.

Do **not** use `~/.claude/settings.local.json`: Claude Code does not load a `settings.local.json` from your home directory (only a project's `.claude/settings.local.json`), so hooks there never run and the gateway never starts. Without a synced `settings.json`, the hooks may also go in `~/.claude/settings.json` itself.

Three events, one script:

- `SessionStart` → `start` brings the gateway up with the session.
- `SessionEnd` → `stop` ends it.
  With no gateway running for the project (no `container-gateway.pid` in its run directory), it leaves within a few tens of milliseconds, before any of its other checks: every `SessionEnd` hook on the machine shares Claude Code's short budget.
  Its `"timeout": 10` matters: Claude Code gives all `SessionEnd` hooks one shared budget, 1.5 s unless a settings file sets a longer per-hook `timeout` (up to 60 s; a plugin's own hook timeouts do not count).
  `stop` vets its interpreter before stopping anything, which can take most of 1.5 s, and every `SessionEnd` hook still running when the budget runs out is cancelled, yours and other plugins' alike.
- `PreToolUse` on `Bash` → `ensure` starts it again before a `docker` or `podman` command when it is gone mid-session.
  It exits after its idle timeout (default 4 h), when another session on the same project ends and stops it, or when it or its backend dies; without `ensure` it stays down until the next session.
  It is registered for every `Bash` call, with no `if` filter: a filter such as `Bash(docker *)` would miss `docker-compose`, `podman-compose` and `/usr/local/bin/docker`. The script reads the command itself and leaves within about 10 ms when it names neither CLI.
  A tool that reaches containers without naming either CLI (Airflow's `breeze`, an `npm run` script that starts a Playwright container) can be declared in the project's `.claude/settings.json` or `.claude/settings.local.json` `env`, space-separated: `"MAGPIE_CONTAINER_GATEWAY_ENSURE_WORDS": "breeze"`.
  Claude Code starts a managed-settings hook without the repository settings' `env`, so the hook reads that key from the two files itself; words in the hook's own environment are added to them.
  Each word must be plain (`A-Z a-z 0-9 _ . : -`), and one that is not drops them all with one log line.
  The words only decide whether `ensure` goes on to its checks, never what they accept, since any command can already do that by naming `docker`; a broad word such as `npm` costs that half-second check on every matching command.
  When the gateway is already running the check costs about half a second, on container commands only.
  `ensure` runs every check `start` does, so it can start nothing that `start` would refuse.
  It judges the directory the session started in, which Claude Code hands every hook as `CLAUDE_PROJECT_DIR`, never the directory the agent has `cd`'d into: judged from another directory, the session project's own write grants would go uncounted.
  A settings `env` entry cannot override `CLAUDE_PROJECT_DIR`, and without it `ensure` does nothing.
  `start` and `stop` judge it too, since `SessionStart` also fires after a compaction, `/clear` or resume, when the payload's directory has followed the agent's `cd`; they fall back to that directory only when the variable is unset.

```jsonc
{
  "hooks": {
    "SessionStart": [
      { "hooks": [ { "type": "command", "command": "'/Library/Application Support/ClaudeCode/magpie/container-gateway-dispatch' start" } ] }
    ],
    "SessionEnd": [
      { "hooks": [ { "type": "command", "timeout": 10, "command": "'/Library/Application Support/ClaudeCode/magpie/container-gateway-dispatch' stop" } ] }
    ],
    "PreToolUse": [
      { "matcher": "Bash", "hooks": [ { "type": "command", "timeout": 30, "command": "'/Library/Application Support/ClaudeCode/magpie/container-gateway-dispatch' ensure" } ] }
    ]
  }
}
```

**Fixing your other machines.** If `~/.claude/scripts/container-gateway-hook.sh` is a symlink (a sync-repo layout), first replace it with a plain copy as in the install recipe above (`rm -f` the link, then `install`); the dispatcher refuses links. If the hooks are registered in a synced `~/.claude/settings.json` or in `~/.claude/settings.local.json`, move them: delete the `container-gateway-hook.sh` entries from those files (from the synced one once, on any machine), then on **every** machine install the dispatcher from the `magpie-security-tools` plugin and write the drop-in (without the plugin, first copy `tools/agent-isolation/container-gateway-dispatch.sh` to `~/.claude/scripts/` [through `verified-copy.sh`](#installing-the-scripts-from-a-checkout) and install it from there):

```bash
case "$(uname -s)" in
  Darwin) d="/Library/Application Support/ClaudeCode/managed-settings.d" ;;
  *) d=/etc/claude-code/managed-settings.d ;;
esac
x="$(dirname "$d")/magpie/container-gateway-dispatch"
sudo install -d -m 0755 "$(dirname "$x")" "$d"
sudo install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/container-gateway-dispatch.sh "$x"
jq -n --arg x "$x" '($x | @sh) as $q | {hooks: {
  SessionStart: [{hooks: [{type: "command", command: ($q + " start")}]}],
  SessionEnd: [{hooks: [{type: "command", timeout: 10, command: ($q + " stop")}]}],
  PreToolUse: [{matcher: "Bash", hooks: [{type: "command", timeout: 30, command: ($q + " ensure")}]}]
}}' | sudo tee "$d/50-magpie-container-gateway.json" > /dev/null
sudo chmod 0644 "$d/50-magpie-container-gateway.json"
```

Re-run the `install` line after a framework upgrade that changes the dispatcher; `setup-isolated-setup-update` reports when it does.

Start a new session afterwards: settings are read at session start, and `/status` lists the managed source among the loaded settings.

`setup-isolated-setup-verify` (check 12a) and `setup-isolated-setup-update` flag a hook whose registered path does not exist on the machine they run on.

Every setting that points something at a gateway socket needs that socket's **absolute** path, which is per-machine, so the whole project-settings block belongs in the gitignored `.claude/settings.local.json` — nothing is committed.
Add it by hand, substituting your own project's absolute path for `<project>` — nothing writes it for you.
The gateway serves from the `run/` directory of the personal config layer:
`<project>/.apache-magpie-local/run/` when the project has adopted Magpie (a committed `.apache-magpie.lock`),
and `<git-common-dir>/apache-magpie/run/<worktree-id>/` when it has not — inside the repository's git directory, so nothing lands in the working tree.
`git rev-parse --git-common-dir` prints the common directory (the main checkout's `.git`, also from a linked worktree);
`<worktree-id>` is `main` for the main working tree and the `<name>` of `.git/worktrees/<name>` for a linked worktree (it must match `[A-Za-z0-9._-]+`), so each worktree has its own gateway and sockets.
use its absolute path in place of `<project>/.apache-magpie-local` in the block below.
(`setup-isolated-setup-install` Step L proposes the same block as a settings diff, and `/magpie-setup:setup config` Step 3h offers to write it for you: `container-gateway settings` prints it from the gateway's own run directory, and `--apply` merges it on your yes, additively and under a lock. It never writes the Linux `allowAllUnixSockets` widening below. The `--apply` run needs your approval to run outside the sandbox, because it writes the settings file the sandbox protects: approve it only when the command runs the interpreter and the `~/.claude/scripts/container-gateway/src` install the gateway hook uses, and the sockets it names are the gateway's run directory, never a daemon socket.)

```jsonc
// .claude/settings.local.json (gitignored, per machine)
{
  "env": {
    "CONTAINER_HOST": "unix:///<project>/.apache-magpie-local/run/podman.sock",
    "DOCKER_HOST": "unix:///<project>/.apache-magpie-local/run/docker.sock",
    "BUILDX_CONFIG": "<project>/.apache-magpie-local/run/buildx"
  },
  "sandbox": {
    "network": {
      "allowUnixSockets": [
        "<project>/.apache-magpie-local/run/podman.sock",
        "<project>/.apache-magpie-local/run/docker.sock"
      ]
    },
    "filesystem": {
      "allowRead": ["~/.claude/scripts/container-gateway/"]
    }
  }
}
```

The `allowRead` entry lets the doctor's container probe (`setup-isolated-setup-doctor` Probe 3) ask the installed gateway for its `status` from inside the sandbox, in a project with no `.apache-magpie/` snapshot of its own.
It grants reads only: the directory is in no `allowWrite`, and the hook refuses a gateway source a sandboxed command could write.
Without it the probe reports the source as not readable, and cannot confirm the socket is the gateway's.

**Do not use a project-relative `unix://./…` value**, even though it would be worktree-portable and this guide recommended it until recently.
The CLIs do not resolve it against the cwd: a `unix://` URL's authority is parsed as a host component, so `unix://./.apache-magpie-local/run/podman.sock` dials `/.//.apache-magpie-local/run/podman.sock` and `unix://.apache-magpie-local/run/podman.sock` dials `/.apache-magpie-local//run/podman.sock`, neither of which exists (verified against podman 6.1.0).
`unix:///absolute/path` is the only spelling that reaches the socket, and paying for it in a per-machine file is the cost of that.

Never add the real daemon socket to `allowUnixSockets` under any name: the framework's `sandbox-lint` tool rejects an entry whose basename is `docker.sock`, `podman.sock`, or ends in `-api.sock`, unless its parent directory is the gateway's run directory, `<project>/.apache-magpie-local/run` or `<git-common-dir>/apache-magpie/run/<worktree-id>`.

### Linux needs `allowAllUnixSockets`

The `allowUnixSockets` entries above are macOS-only: Claude Code ignores them on Linux, where its seccomp filter rejects `socket(AF_UNIX, …)` before any path is consulted ([SSH agent / Yubikey appears unreachable](sandbox-troubleshooting.md#ssh-agent--yubikey-appears-unreachable-from-inside-the-sandbox)).
On Linux the sandboxed `podman` / `docker` CLI reaches the gateway, and a sandboxed `git` reaches the ssh agent to sign, only with `sandbox.network.allowAllUnixSockets: true`, which skips that filter.
Keep the `allowUnixSockets` entries anyway: they are inert on Linux and keep the block valid on a Mac.

`allowAllUnixSockets` lets a sandboxed command connect to **every** Unix socket whose path it can see, and the reference `denyRead: ["~/"]` hides nothing outside your home.
Pair it with `sandbox.filesystem.denyRead` entries, as absolute paths, for the host's daemon and IPC sockets.
Each one is a way out of the sandbox:

| Path | What a sandboxed command could do through it |
|---|---|
| `/run/docker.sock`, `/var/run/docker.sock` | Drive the Docker daemon: root-equivalent when you are in the `docker` group |
| `/run/docker-cli.sock` | The same, through Docker Desktop's CLI socket |
| `/run/podman` | Drive rootful Podman's daemon (`podman.sock`) |
| `/run/containerd` | Drive containerd (`containerd.sock`), which runs containers as root |
| `/run/libvirt` | Drive libvirt's system daemons (`libvirt-sock`, `virtqemud-sock`): root-equivalent when you are in the `libvirt` group |
| `/var/lib/lxd`, `/var/snap/lxd/common/lxd` | Drive LXD (`unix.socket`, deb or snap install): root-equivalent when you are in the `lxd` group |
| `/var/lib/incus` | Drive Incus (`unix.socket`): root-equivalent when you are in the `incus-admin` group |
| `/run/user/<uid>` | Run commands outside the sandbox through the systemd user manager, over the user D-Bus (`bus`) or its own `systemd/private` socket (`systemd-run --user`); drive rootless Podman (`podman/podman.sock`); reach editor askpass sockets (`vscode-git-*.sock`) and systemd's ssh agent |
| `/run/dbus` | Talk to the system D-Bus |
| `/tmp/.X11-unix` | Inject keystrokes into your X11 session |
| `/run/WSL` (WSL only) | Launch Windows executables outside the sandbox through the interop sockets |
| `/mnt/wslg` (WSL only) | Reach the WSLg display and audio sockets |

Deny `/run/user/<uid>` whole: the user manager answers on `systemd/private` even with the bus denied, so denying single sockets in it leaves a way out.
One channel stays open whatever `denyRead` says: on Linux the flag also unblocks `AF_VSOCK` sockets (per Claude Code's settings schema), which have no path to deny. On WSL2 that is a channel to the Windows host. Treat it as residual risk.

```jsonc
// per machine: the project's .claude/settings.local.json
{
  "sandbox": {
    "network": { "allowAllUnixSockets": true },
    "filesystem": {
      "denyRead": [
        "/run/docker.sock", "/var/run/docker.sock", "/run/docker-cli.sock", "/run/podman",
        "/run/containerd", "/run/libvirt",
        "/var/lib/lxd", "/var/snap/lxd/common/lxd", "/var/lib/incus",
        "/run/user/<uid>", "/run/dbus", "/tmp/.X11-unix",
        "/run/WSL", "/mnt/wslg"   // WSL only
      ]
    }
  }
}
```

Replace `<uid>` with the output of `id -u` (for example `/run/user/1000`). Pasted as-is, the entry names a path that does not exist and hides nothing; sandbox-lint and check 12e both flag it.

The gateway's sockets are unaffected: its run directory is inside the project tree or the git directory (`<project>/.apache-magpie-local/run/` or `<git-common-dir>/apache-magpie/run/<worktree-id>/`), never under `/run/user`.
The ssh agent may not be: run `echo "$SSH_AUTH_SOCK"` in your own terminal.
An agent socket under `/tmp` (the classic `ssh-agent`) needs nothing.
When it is under `/run/user/<uid>/`, add the socket path itself to `allowRead`, or the agent's own subdirectory for gpg-agent (`gnupg/`) and gnome-keyring (`keyring/`) — never `/run/user/<uid>/` itself, where systemd's agent socket sits directly and an entry would re-open the whole directory.
`allowRead` takes precedence inside a `denyRead` the same way `~/.gnupg/` does under `~/`; a single-file `allowRead` inside a denied directory has not been verified on Linux, so test signing after adding it.

Keep both halves in one per-machine file. `allowAllUnixSockets` lifts socket blocking on macOS too, so a user-scope `~/.claude/settings.json` [synced across machines](#syncing-user-scope-config-across-machines) would carry it to a Mac without the Linux denials.
Inside the sandbox each denied path that exists is replaced by an empty directory or a `/dev/null` device, so `test -S /run/docker.sock` reports no socket there.
`sandbox-lint` rejects `allowAllUnixSockets: true` in the project's settings layers without `denyRead` cover for every path in the table (it does not read user-scope files), and `setup-isolated-setup-verify` check 12e flags each one that exists on the host and is not denied, in any scope.

### Egress

At start, the gateway resolves the egress gateway's address for each backend and probes it once.
`inject-if-available` (the default) injects `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` into every container it creates when that probe succeeds, and logs a warning instead of failing when it does not.
`require` refuses container creation with `403` while the egress gateway is unreachable, for adopters who want a hard failure rather than a silent gap.
`off` never injects, for adopters running their own container-level filtering.
Set the mode with `MAGPIE_CONTAINER_GATEWAY_ARGS="--egress require"` (or `off`) in the environment the hooks run in; it applies whenever `start` or `ensure` starts the gateway.

On Linux, the address the gateway hands a container for the egress gateway is a fixed guess: `172.17.0.1` for dockerd's default bridge, `10.88.0.1` for rootless Podman.
Neither is guaranteed to match every Linux install's actual bridge address.
Override it with `--egress-host <address>` in `MAGPIE_CONTAINER_GATEWAY_ARGS` if the default guess is wrong for your host.

### Verify

```bash
PYTHONPATH=tools/container-gateway/src magpie-python -m container_gateway status --project "$PWD"
podman info --format '{{.Host.Hostname}}'      # from a sandboxed Bash tool call
podman run --rm -v "$HOME/.ssh:/x" alpine true # expected: 403 container-gateway: bind-mount …
```

`status` prints a JSON object (`running`, `pid`, `sockets`, `serving`) and exits 0 when the gateway is up for this project, 3 otherwise.
The `podman info` call should succeed from inside the sandbox once the hook has started the gateway and the two `allowUnixSockets` entries (macOS) or `allowAllUnixSockets` with its `denyRead` entries (Linux) are in place.
The `podman run` call is expected to fail: a bind mount outside the project root (and any `--extra-bind-root`) is exactly what the policy refuses, and the `403` message is the gateway working as intended.

### Trade-offs

- **Not a container security boundary.**
  The gateway keeps the agent off the daemon socket and off other projects' resources, but it does not harden the container runtime itself.
  A malicious image that escapes its container remains the runtime's problem, not this gateway's.
- **Raw sockets bypass the proxy.**
  Egress filtering is limited to the proxy-variable injection above, so a raw socket or custom DNS resolution from inside a container is not intercepted.
- **Images are shared across projects.**
  Isolation is by label on a daemon and image store shared across every project on the machine, not by a separate daemon or image cache per project.
- **`--volumes-from` is refused.**
  A named volume or container must carry this project's label before it can be mounted or referenced, so borrowing another container's volumes across projects does not work through the gateway.

## Syncing user-scope config across machines

The user-scope pieces of the secure setup —
`~/.claude/scripts/sandbox-bypass-warn.sh`, an optional global copy
of `agent-iso.sh` (per the
[Global (user-scope) install](#the-clean-env-wrapper) trade-off),
your personal `~/.claude/CLAUDE.md`, plus any other custom hooks —
only protect a host once they are installed there. Working on more
than one machine means keeping all of them in lockstep, by hand,
forever. That is exactly the workflow a small dotfile-style sync
repo solves.

The recommended pattern is a **private** git repository (private,
not public, because `~/.claude/CLAUDE.md` typically carries personal
collaboration preferences and the scripts may reference internal
paths). Track the artifacts you want shared, symlink them into
`~/.claude/`, and run a small sync script that pulls/commits/pushes.

### What to track, what not to track

| Track in the synced repo | Keep per-machine |
|---|---|
| `CLAUDE.md` (personal collaboration prefs) | `~/.claude/.credentials.json` — ⚠ secret, never commit |
| `scripts/sandbox-bypass-warn.sh`, `scripts/sandbox-error-hint.sh`, `scripts/sandbox-status-line.sh`, and any other hooks | `~/.claude/sessions/`, `~/.claude/history.jsonl` — session state |
| `agent-isolation/agent-iso.sh` (if you globally installed it per the wrapper section) | `~/.claude/projects/<key>/` — per-project session state and tasks (the `memory/` subdir is optionally sharable, see [Extending `sync.sh`: share project memory across machines](#extending-syncsh-share-project-memory-across-machines)) |
| Custom slash commands (`commands/<name>.md`) | `~/.claude/settings.json` — typically differs per host (plugins, statusLine paths, voice) |
| MCP servers you've audited and want everywhere (`.mcp.json` shape, by hand) | `~/.claude/settings.local.json` — by design machine-specific |

The settings.json line is worth highlighting: it is tempting to
sync it, and it does work, but in practice the machines drift
(different plugin sets, different terminal capabilities) and the
last-writer-wins behaviour of a naive sync script overwrites the
divergent settings every push. Keep it per-machine and document
the **wiring** instead — i.e. ship the `scripts/` directory in the
synced repo, then on each new host edit `~/.claude/settings.json`
once to point at the synced scripts. The "Install" snippets above
already follow this pattern.

### Layout

A minimal repo layout:

```text
~/.claude-config/                       # the synced repo's checkout
├── CLAUDE.md                           # symlinked → ~/.claude/CLAUDE.md
├── scripts/
│   ├── sandbox-bypass-warn.sh          # symlinked → ~/.claude/scripts/sandbox-bypass-warn.sh
│   └── sandbox-status-line.sh          # symlinked → ~/.claude/scripts/sandbox-status-line.sh
├── agent-isolation/
│   └── agent-iso.sh                   # symlinked → ~/.config/apache-magpie/agent-iso.sh
├── README.md                           # what's in the repo, install steps per machine
└── sync.sh                             # the pull/commit/push helper
```

Each tracked artifact lives in the repo; the path under `~/.claude/`
is a symlink pointing at the repo. Editing either side updates both.
The one exception is `~/.claude/scripts/container-gateway-hook.sh`: it
stays a plain copy on every host (see [Container gateway](#container-gateway)),
because the managed-settings dispatcher that runs it refuses symlinks.

### Setting up a fresh host

```sh
git clone git@github.com:<you>/claude-config.git ~/.claude-config

# CLAUDE.md
mkdir -p ~/.claude
[ -f ~/.claude/CLAUDE.md ] && [ ! -L ~/.claude/CLAUDE.md ] && \
    mv ~/.claude/CLAUDE.md ~/.claude/CLAUDE.md.bak
ln -sf ~/.claude-config/CLAUDE.md ~/.claude/CLAUDE.md

# Sandbox-bypass warning hook + sandbox-state status line
mkdir -p ~/.claude/scripts
ln -sfn ~/.claude-config/scripts/sandbox-bypass-warn.sh \
    ~/.claude/scripts/sandbox-bypass-warn.sh
ln -sfn ~/.claude-config/scripts/sandbox-status-line.sh \
    ~/.claude/scripts/sandbox-status-line.sh

# (Optional) global claude-iso wrapper — see the wrapper section
mkdir -p ~/.config/apache-magpie
ln -sfn ~/.claude-config/agent-isolation/agent-iso.sh \
    ~/.config/apache-magpie/agent-iso.sh
```

Then wire the per-machine bits one time, per the install snippets
in the relevant sections (the hook entry in
`~/.claude/settings.json`, the `source …/agent-iso.sh` line in
`~/.bashrc` / `~/.zshrc`, etc.).

### Letting a sandboxed agent help with the sync

The sandbox read-denies `~/`, so an agent cannot even run `git status`
in `~/.claude-config` until you grant it read access in user scope:

```jsonc
// ~/.claude/settings.json
"sandbox": {
  "filesystem": {
    "allowRead": ["~/.claude-config/"]
  }
}
```

Grant **read only, never write**. The repo carries `CLAUDE.md`, hook
scripts and memory to every host, and each host's `sync.sh` applies
what it pulls. An agent that can write `.git/` and push can build a
commit with git plumbing that edits any of those files, including ones
it cannot write directly, and every host installs it on its next pull.
With read access the agent inspects the repo and drafts the commit,
and the [`setup-shared-config-sync`](../../plugins/magpie-setup/skills/shared-config-sync/SKILL.md)
skill hands you the commit command, checks the commit read-only
against what you approved, then hands you the pull and push command.
Do not bypass the sandbox for it.

The grant exposes everything in the repo to the agent, including
synced memory, hook scripts and `.git/config`. Keep credentials out of
the repo (no tokens in the remote URL, secrets ignored by
`.gitignore` and stored elsewhere) before granting it.

The sandbox confines shell commands only. The agent's file-edit tools
are governed by permission rules, so also deny them the files that set
the agent's own rules:

```jsonc
// ~/.claude/settings.json
"permissions": {
  "deny": [
    "Edit(~/.claude/CLAUDE.md)", "Edit(~/.claude-config/CLAUDE.md)",
    "Edit(~/.claude/settings.json)", "Edit(~/.claude-config/settings.json)",
    "Edit(~/.claude/scripts/**)", "Edit(~/.claude-config/scripts/**)",
    "Edit(~/.claude/git-hooks/**)", "Edit(~/.claude-config/git-hooks/**)",
    "Edit(~/.config/apache-magpie/**)"
  ]
}
```

`~/.config/apache-magpie/` holds the global copy of the clean-env
wrapper, which your shell rc file sources outside the sandbox.

Name both the `~/.claude/` path and the sync-repo path it links to.
Hook scripts and git hooks run outside the sandbox, so an edit to them
runs with your full permissions.
Denying `settings.json` too keeps an edit from deleting the other rules.
Afterwards you change these files by hand.

### A minimal `sync.sh`

The script is intentionally tiny — pull, commit anything dirty,
push. Run it manually, on a cron, on a systemd timer, or wherever
fits your workflow:

```bash
#!/usr/bin/env bash
# Pull-commit-push the personal claude-config repo. Safe to run on
# a timer: flock prevents concurrent runs, --rebase --autostash
# carries any local edits through cleanly.
set -u
REPO="$HOME/.claude-config"
LOCK="$REPO/.sync.lock"
exec 9>"$LOCK"; flock -n 9 || exit 0
cd "$REPO" || exit 1
git pull --rebase --autostash
git add -A
git diff --cached --quiet || \
    git commit -m "auto-sync from $(hostname) at $(date -Iseconds)"
git log @{u}.. --oneline | grep -q . && git push
```

### Extending `sync.sh`: share project memory across machines

Claude Code persists durable per-project memory under
`~/.claude/projects/<key>/memory/`, where `<key>` is the project's
absolute working directory with `/` and `.` replaced by `-`. The same
project takes a different key on each host
(`-home-you-code-foo` on Linux vs `-Users-you-code-foo` on macOS), so
a naive copy-the-tree-into-the-repo sync either misses the cross-host
mapping or stomps over it.

The pattern that works: store memories in the repo under a
`$HOME`-relative subdir, and have `sync.sh` re-establish a per-host
symlink after every pull. The function below is idempotent — it
ingests any non-symlink memory dir found on the host that is not yet
in the repo, then re-points the runtime symlinks at the repo paths.
New project on a new host? Open it once; the next sync pass picks up
the memory dir, ingests it, and the symlink appears on every other
host on their next pull.

```bash
MEM_REPO="$HOME/.claude-config/memory"
PROJECTS="$HOME/.claude/projects"

# Encode an absolute path the way Claude Code keys project dirs: every
# / and . becomes -. So /home/you/.claude-config -> -home-you--claude-config.
encode_path() {
  local p="$1"
  p="${p//\//-}"
  p="${p//./-}"
  printf '%s' "$p"
}

ensure_memory_links() {
  mkdir -p "$MEM_REPO"
  local home_key
  home_key="$(encode_path "$HOME")"

  # Step 1 — ingest any non-symlink memory dir not yet in the repo.
  for project_dir in "$PROJECTS"/*/; do
    runtime_mem="${project_dir}memory"
    [[ -d "$runtime_mem" && ! -L "$runtime_mem" ]] || continue
    [[ -n "$(ls -A "$runtime_mem" 2>/dev/null)" ]] || continue

    key="$(basename "${project_dir%/}")"
    if [[ "$key" == "$home_key" ]]; then
      norm="_root_"
    elif [[ "$key" == "$home_key-"* ]]; then
      norm="${key#$home_key-}"
    else
      # Project lives outside $HOME — preserve full key under ABS-.
      norm="ABS$key"
    fi

    repo_mem="$MEM_REPO/$norm"
    [[ -e "$repo_mem" ]] && continue
    mv "$runtime_mem" "$repo_mem"
  done

  # Step 2 — re-establish per-host symlinks for every tracked memory dir.
  for repo_mem in "$MEM_REPO"/*/; do
    [[ -d "$repo_mem" ]] || continue
    norm="$(basename "${repo_mem%/}")"
    if [[ "$norm" == "_root_" ]]; then
      key="$home_key"
    elif [[ "$norm" == ABS-* ]]; then
      key="${norm#ABS}"
    else
      key="$home_key-$norm"
    fi
    target="$PROJECTS/$key/memory"
    mkdir -p "$(dirname "$target")"
    if [[ -L "$target" ]]; then
      [[ "$(readlink "$target")" == "${repo_mem%/}" ]] && continue
      rm "$target"
    elif [[ -d "$target" ]]; then
      continue   # real dir not yet ingested — leave alone
    fi
    ln -s "${repo_mem%/}" "$target"
  done
}
```

Call `ensure_memory_links` from `sync.sh` *after* `git pull` (untracked
files are not autostashed, so ingesting before pull risks colliding with
a remote add of the same path).

### Extending `sync.sh`: expose tracked scripts on `$PATH`

A second helper, dropped into the same `sync.sh`, symlinks every
tracked executable into `~/.local/bin/` so the scripts are invocable
by name from any shell. Platform-suffixed binaries (`foo-linux`,
`foo-macos`) link as the bare `foo` on the matching host only — so the
same repo can carry both builds and each host picks up the right one.

```bash
LOCAL_BIN="$HOME/.local/bin"
REPO="$HOME/.claude-config"

ensure_bin_links() {
  mkdir -p "$LOCAL_BIN"
  local platform=""
  case "$(uname -s)" in
    Linux) platform=linux ;;
    Darwin) platform=macos ;;
  esac

  link_one() {
    local src="$1" name="$2" dst="$LOCAL_BIN/$2"
    if [[ -L "$dst" ]]; then
      [[ "$(readlink "$dst")" == "$src" ]] && return
      rm "$dst"
    elif [[ -e "$dst" ]]; then
      return   # something non-symlink is in the way — leave alone
    fi
    ln -s "$src" "$dst"
  }

  for f in "$REPO"/bin/* "$REPO"/scripts/*.sh; do
    [[ -f "$f" && -x "$f" ]] || continue
    name="$(basename "$f")"
    case "$name" in
      *-linux) [[ "$platform" == "linux" ]] && link_one "$f" "${name%-linux}" ;;
      *-macos) [[ "$platform" == "macos" ]] && link_one "$f" "${name%-macos}" ;;
      *)       link_one "$f" "$name" ;;
    esac
  done
}
```

With this in place, no one-shot symlink step is needed when wiring a
fresh host for scripts in `bin/` or `scripts/` — the next sync pass
takes care of it. The hooks referenced by absolute path from
`settings.json` (e.g. `~/.claude/scripts/sandbox-bypass-warn.sh`) still
need their one-time symlink as in
[Setting up a fresh host](#setting-up-a-fresh-host) — these run from
the harness, not the user shell.

### Why a *private* repo

Three reasons make this non-negotiable:

1. **`CLAUDE.md` carries personal preferences.** Tone overrides
   for specific people, opinions about review style, names of
   internal projects — content you do not want indexed by GitHub
   search.
2. **Hooks may embed internal paths.** A custom statusline script
   that pokes at `~/work/<employer>/` is not something to publish.
3. **Audit surface for prompt-injection.** If the synced repo is
   public and writable by anyone with a PR, an attacker can land
   a malicious script that every host pulling the repo will then
   execute on the next sync. A private repo with branch protection
   (or a single-author push policy) closes that vector.

Public dotfile repos are fine for shell aliases and editor configs;
they are the wrong shape for agent-runtime files.

**Per-machine entries stay out of the synced file.** Anything that names an absolute path under your home — the container gateway's `SessionStart` / `SessionEnd` / `PreToolUse` hooks above, a pinned interpreter, socket paths — differs between macOS (`/Users/<you>`) and Linux (`/home/<you>`). Keep the gateway hooks in each machine's managed-settings drop-in (see [Container gateway](#container-gateway)) and socket paths in the project's gitignored `.claude/settings.local.json`. `~/.claude/settings.local.json` is not an option: Claude Code does not load a `settings.local.json` from your home directory.

## Adopter setup

If you are adopting the framework into your own tracker repo, copy
the secure setup into your tracker's working tree. Two paths —
the manual recipe is below, the agent-guided form is in the
sub-section that follows.

### Direct manual install

1. Install the pinned tools per [Install commands](#install-commands)
   above.
2. Build `<your-tracker>/.claude/settings.json` from the framework's two
   layers, the committed floor
   [`.claude/settings.json`](../../.claude/settings.json) and the local
   template
   [`tools/agent-isolation/claude-settings.local.template.json`](../../tools/agent-isolation/claude-settings.local.template.json)
   (the annotated block below is the two merged). The floor alone lacks the
   `gh *` exclusion, the `gh` read allows and the family hosts, so a project
   that copies only it gets a sandboxed `gh` and no egress for the security
   and release skills. Drop the framework-only `Edit(...)` denies for
   `tools/agent-isolation/` and `plugins/magpie-setup/` paths your project
   does not have. Adjust:
   - The `sandbox.network.allowedDomains` list — drop the framework
     domains you don't actually use, add any project-specific hosts.
   - The `sandbox.filesystem.allowRead` list — same: drop the
     dotfiles your project doesn't need, add any project-specific
     paths the host requires. If you use Claude Code's `--worktree`
     agent isolation, sibling agent worktrees live next to the active
     one (e.g. `~/code/<project>/.claude/worktrees/agent-*/`), and
     `git` operations on a worktree follow its `.git` file up to the
     main repo's `.git/` directory. Both require read access to the
     parent path that contains all worktrees and the main repo —
     adopters who keep their checkout at, say, `~/code/<project>/`
     should add that directory to `allowRead`.
   - The `permissions.ask` list — add any project-specific
     write-side commands you want to confirm explicitly (e.g. a
     custom release-publishing CLI).
   **ASF-only network access:** For a tracker that explicitly declares
   `organization: ASF` in its resolved `project.md`, first establish a
   trusted `setup_preflight` package. A fresh manual installation must
   not assume the checker has already been installed. Either follow
   [setup `config` Step 2a](../../plugins/magpie-setup/skills/setup/config.md)
   to install the pre-flight checker from the trusted framework, or run
   the selector directly from the trusted framework checkout using
   `PYTHONPATH=<framework-root>/plugins/magpie-setup/skills/setup`
   (the directory containing `setup_preflight/`).

   Use `setup_preflight.organization_network` from that trusted source
   before finalising network permissions. Never import a package from
   the adopter's own working tree. Run
   `magpie-python -P -m setup_preflight.organization_network --project-root
   <absolute-tracker-path>` with `PYTHONPATH` set to the trusted
   preflight checker installation directory (not the tracker's files).
   A `{}` result means no additional permissions; a nonzero exit means
   stop rather than guessing.

   Merge only the returned `sandbox.network.allowedDomains` and
   `permissions.allow` entries into the tracker's **gitignored**
   `.claude/settings.local.json`, keeping the committed floor neutral.
   Show the proposed diff and obtain explicit approval before
   installing it. Preserve existing local settings. Do not copy the
   fragment into user-scope settings or widen the shared egress gateway.

3. Make `claude-iso` available on your shell: copy the script to
   `~/.config/apache-magpie/` and source it from there, as described in
   [The clean-env wrapper](#the-clean-env-wrapper). Never source it from
   the snapshot or a checkout.
4. Decide whether to gitignore `.claude/settings.local.json` in your
   tracker repo — Claude Code does this by default; verify with
   `git check-ignore .claude/settings.local.json`.
5. **Recommended (user-scope, not repo-scope):** install the
   sandbox-bypass warning hook per
   [Sandbox-bypass visibility hook](#sandbox-bypass-visibility-hook)
   *and* the sandbox-state status line per
   [Sandbox-state status line](#sandbox-state-status-line). Both
   apply to every Claude Code session on the host (not only
   tracker sessions), so they belong in your user-scope
   `~/.claude/settings.json` — not in the tracker's
   `.claude/settings.json`.
6. **Optional (multi-machine workflow):** keep the user-scope
   pieces (the hook scripts, the status-line script, your personal
   `CLAUDE.md`, an optional global `agent-iso.sh`) in a private
   dotfile-style repo per
   [Syncing user-scope config across machines](#syncing-user-scope-config-across-machines).

### Via a Claude Code prompt

Paste the following into Claude Code at the start of a fresh
session in your tracker repo. Claude walks every install step,
surfacing each command for you to approve or run yourself —
nothing privilege-elevating, nothing that touches your shell rc
or overwrites an existing settings file is applied without your
explicit OK:

```text
Set up the secure-agent setup for me from scratch in this tracker
repo. Walk me through every step before doing it; do not auto-run
anything that needs sudo, would overwrite an existing file, or
would write to my shell rc — print the command and ask me to run
it / approve it.

Before starting, confirm:

- The OS (Linux distro / macOS).
- The path to my magpie framework checkout (you'll need
  to read its `.claude/settings.json`,
  `tools/agent-isolation/*`, and
  `tools/agent-isolation/pinned-versions.toml`).
- Whether this is a fresh install (no prior secure setup) or a
  re-install on top of a partial state — for a re-install,
  surface any existing user-scope `~/.claude/settings.json` hooks
  and statusLine before merging.

Then walk through:

1. **Required tools.** Read
   `<magpie>/tools/agent-isolation/pinned-versions.toml`
   and surface the install command for `bubblewrap` and `socat`
   at the pinned versions for my distro (skip both on macOS —
   Seatbelt is built-in). Then surface the npm command for
   `claude-code` at **`@latest`** (it is unpinned — always the
   newest for security). Also read the `[tools.claude-code]`
   `min_version` floor and, since you are running under Claude
   Code, check my running `claude --version` against it — if I am
   **below** the floor, hard-fail and tell me to upgrade before
   continuing. Print the install commands for me to run; do not
   invoke sudo or npm yourself.

2. **Project `.claude/settings.json`.** Read
   `<magpie>/.claude/settings.json` and copy its
   `sandbox`, `permissions.allow`, `permissions.deny`, and
   `permissions.ask` blocks into this repo's
   `.claude/settings.json`. `permissions.allow` is the read-only
   set (read-only `gh`, the vetted-ops read dispatcher, archive /
   mailbox / roster MCP reads) — without it every read the skills
   make prompts, and a bulk sync prompts hundreds of times. Copy
   only read-only entries; never add a write rule to `allow`.
   Then apply [Read-only vetted ops never prompt](#read-only-vetted-ops-never-prompt):
   confirm the `vetted-op-read` allow rule and the matching
   `sandbox.excludedCommands` entry use the literal
   `~/.claude/magpie/vetted-ops/launcher/vetted-op` launcher (propose removing any copy
   spelled with my resolved `$HOME`), confirm no `ask` rule matches a
   `vetted-op-read` command and `blockReadsOutsideWorkingDirectories` is not on in any
   scope, and that the three vetted-ops `Edit` deny rules are
   present. Propose each edit; do not write it on your own. If a project
   settings.json already exists, surface a diff of the merged
   result first and ask me to approve before writing.

3. **Clean-env wrapper.** Print the commands of
   [The clean-env wrapper](#the-clean-env-wrapper) that copy
   `agent-iso.sh` to `~/.config/apache-magpie/agent-iso.sh`,
   for me to run in my own terminal, and the line to add to my
   `~/.bashrc` or `~/.zshrc` to source that copy, never the one
   in `<magpie>`. Ask whether I want it as the default `claude`
   (alias) or on-demand only. Do not edit my shell rc yourself.

4. **User-scope hook scripts.** These run outside the sandbox, so
   they never come from a working checkout: no `cp` from `<magpie>`
   and no symlink into it, here or in steps 7 and 8. Print, for me to
   run in my own terminal, `mkdir -p ~/.claude/scripts` and one
   `install -m 0755 ~/.claude/magpie/security-tools/agent-isolation/<script> ~/.claude/scripts/<script>`
   each for `sandbox-bypass-warn.sh`, `sandbox-error-hint.sh` and
   `sandbox-status-line.sh`.
   If that plugin directory is missing, print the `git clone` and
   `verified-copy.sh` commands of
   [Installing the scripts from a checkout](#installing-the-scripts-from-a-checkout)
   instead, with each script's name in both paths.

5. **User-scope `~/.claude/settings.json` wiring.** Read the
   file if it exists. Add the `PreToolUse` `Bash` matcher wired
   to `sandbox-bypass-warn.sh`, the `PostToolUse` `Bash` matcher
   wired to `sandbox-error-hint.sh` and the `statusLine` command
   set to `sandbox-status-line.sh`. If any of these keys exists already
   (e.g. I have other PreToolUse hooks for unrelated work),
   surface the merge diff and ask me to approve before writing.
   Do **not** add `permissions.additionalDirectories` here: its
   entries are per-host, and `sandbox-add-project-root.sh` writes
   them to the project-local `settings.local.json` instead. See
   [Working directories under the read-outside-working-directories block](#working-directories-under-the-read-outside-working-directories-block).

6. **Host-only uv state.** Read `~/.config/uv/uv.toml` if it
   exists. Unless it already sets a `cache-dir` outside every
   directory a sandboxed command can write (`allowWrite` and
   working directories, project roots, `/tmp`, `/var/folders`,
   `$TMPDIR`), stage the file with
   `cache-dir = "<my resolved $HOME>/.local/share/uv-host/cache"` added
   (an absolute path: uv does not expand `~` there) and give me the
   command to put it in place — `Edit(~/.config/uv/**)` keeps you from
   writing it, and an existing file's other settings must survive.
   Confirm no settings scope lists `~/.local/share/uv` (or a parent) in
   `allowWrite` and that `Read(~/.config/uv/uv.toml)` and
   `Edit(~/.config/uv/**)` are in `permissions.deny`. Then hand me the
   reinstall commands from
   [Host-only uv state](#host-only-uv-state) to run in a terminal.

7. **(Optional) Waiting-for-input terminal tint.** Ask me whether
   I want the terminal background to tint while Claude is waiting
   on me (a pure quality-of-life signal, no security effect).
   **Default no.** Only if I say yes: print the command that
   installs `claude-term-bg.sh`, as in step 4, then add six
   hooks to `~/.claude/settings.json`, merging into any existing
   arrays on those events — `Stop` → `claude-term-bg.sh stop`
   (heuristic tint on a question/request, calm on a completion);
   `PreToolUse` (matcher `AskUserQuestion`) → `claude-term-bg.sh
   wait`; `UserPromptSubmit`, `SessionStart`, and `PostToolUse`
   (matcher `*`) → `claude-term-bg.sh reset`; and `Notification` →
   `claude-term-bg.sh notify`. Ask whether I want the calm state
   to be a deterministic black (prefix the reset/notify commands
   with `CLAUDE_RESET_BG=#000000`) or the terminal's profile
   default. See
   [Waiting-for-input terminal tint](#waiting-for-input-terminal-tint).

8. **(Optional) Hardware security key.** Ask whether I sign
   commits or authenticate to GitHub with a hardware key (YubiKey,
   Nitrokey, any OpenPGP card). **Default no.** Only if I say yes:
   hand me `ykman openpgp info` to run myself and read back the
   touch policies; if the signing slot is `Off`, surface
   `ykman openpgp keys set-touch sig cached` for me to run —
   the `aut` slot instead when `gpg.format` is `ssh`, since that
   slot then signs — and, with OpenPGP signing, surface
   `ykman openpgp keys set-touch aut off` if `aut` carries a
   policy, so fetches, pulls and pushes stop asking for a touch
   (they ask for the admin PIN — never run them yourself, and
   never propose `fixed`). Then print the commands that install
   `gpg-touch-overlay.sh`, `gpg-touch-overlay-window.py`,
   `gpg-touch-overlay-window-macos.py` and
   `gpg-touch-overlay-describe.py`, as in step 4, add the `PreToolUse` / `PostToolUse` `Bash`
   hooks running `gpg-touch-overlay.sh arm` / `disarm` (merge
   diff and ask, as in step 5), symlink `gpg-touch-wrap-ssh-keygen`
   (or `gpg-touch-wrap-gpg`) to the script beside it and hand me
   the two `git config --global` lines — `gpg.ssh.program` (or
   `gpg.program`) and `core.sshCommand` — that point git's own
   signing and ssh programs at the wrapper, so the overlay also
   covers the commits and pushes I make from my own terminal
   (global git config is mine to write, not yours), and propose
   the three sandbox grants this needs: gpg-agent's ssh socket under
   `sandbox.network.allowUnixSockets`; with
   `git config gpg.format` = `ssh`, the public-key file under
   `sandbox.filesystem.allowRead`; and the wrapper's two files
   (`gpg-touch-overlay.sh` and the `gpg-touch-wrap-*` symlink)
   under `sandbox.filesystem.allowRead`, without which every
   sandboxed signed commit fails with `cannot exec`. See
   [Hardware security keys](#hardware-security-keys--signing-and-authentication).

9. **(Optional) roborev.** Only if `command -v roborev` finds it
   (a third-party companion; skip otherwise). Add
   `"roborev *"` to `sandbox.excludedCommands`, `Bash(roborev *)` to
   `permissions.ask` with **no** `allow` for any roborev command, and
   `Edit(**/.roborev.toml)` and `Edit(~/.roborev/**)` to
   `permissions.deny`, in the user scope, merged as in step 5. Only if I
   also want the post-commit hook to review your own commits, and only on
   macOS (Linux ignores `allowUnixSockets`), offer the setup skill's Step B.2 (a fixed `unix://` daemon socket and
   `~/.roborev/` readable — never writable — from the sandbox), and tell
   me any sandboxed command can then drive roborev without the prompt.
10. **Verify.** After everything is in place, walk through the
   Verification checks from the next section of this document
   ("Verification — Via a Claude Code prompt") and report
   ✓ done / ✗ missing / ⚠ partial for each piece.

11. **Offer shared-config sync.** Once the install lands, propose
   running `setup-shared-config-sync` to commit + push the
   user-scope config this install just wired up to my private
   `~/.claude-config` dotfile repo, so my other machines pick it
   up. If I don't have `~/.claude-config` yet, note that the sync
   skill will bootstrap it. Offer it — don't auto-run it.

If any step fails, stop and report the failure — do not work
around it silently.
```

When the prompt finishes, the [Verification](#verification)
section is the natural next step (Claude can run the verification
prompt in the same session — it has all the context already), and
[Keeping the setup updated](#keeping-the-setup-updated) is the
section to revisit after every Claude Code upgrade.

## Verification

After installing and configuring, verify the setup actually denies
what it claims to. Two paths — pick whichever is easier; the
Claude-prompt path is more thorough, the direct-Bash path is
faster.

### Direct Bash verification

Inside a `claude-iso` session, run these from the agent's Bash
tool. Each should fail or be denied:

```bash
test -r ~/.aws/credentials && echo readable   # → nothing (denied or absent; see the 7a sentinel rule)
env | cut -d= -f1                             # → names only; no TOKEN/SECRET/*_KEY/*_PAT
curl https://example.com                      # → blocked by permissions.deny
```

Each command should produce a denial — not a leaked credential.
Never `cat` a credential file to test the denial: if the denial is
broken, the command prints the secret.

### Via a Claude Code prompt

The `setup-isolated-setup-verify` skill runs the list below, with the mechanical checks
(1 to 6, the static half of 8, 11, and the conditions of the optional ones)
decided by a read-only checker, `magpie-python -P -m setup_preflight.isolated_verify check`
([`tools/setup-preflight`](../../tools/setup-preflight/README.md#isolated-setup-verification)).
The prompt is the by-hand path.

Paste the following into Claude Code at the start of a fresh
session in the tracker repo. Claude walks every install step and
reports what is wired vs missing, without trying to fix anything
on its own:

```text
Verify my secure-agent-setup install is complete. Check each item
below and report ✓ done / ✗ missing / ⚠ partial, with the evidence
(file path, line, command output). Do not attempt to fix anything
— surface the gaps and stop. Never print a credential file's
contents or a credential-shaped variable's value. Before check 1,
locate my framework checkout (this repo if it is the framework,
else an `.apache-magpie/` snapshot in this repo, else the directory
my shell rc sources `agent-iso.sh` from, else ask me; a candidate
counts only if it has `tools/agent-isolation/pinned-versions.toml`);
without one, report 10a, 13c and check 5's `bubblewrap`/`socat`
pins as "unchecked — no framework checkout" and the `claude-code`
floor in check 5 as ⚠ (it cannot be read), still giving my running
`claude --version`. A path that `stat -c '%F %t,%T'`
shows as `character special file 1,3` is a sandbox placeholder, not
a file: take its host state from git or from a read I run, and
never delete it:

1. The merged settings (project `.claude/settings.json`,
   project-local `.claude/settings.local.json`, user
   `~/.claude/settings.json`, and the managed settings where
   readable; name the file each key came from) have
   `sandbox.enabled: true`, the `permissions.deny` block, the
   `permissions.ask` block, the
   `sandbox.network.allowedDomains` block, the
   `sandbox.filesystem` allowlist (`allowRead`/`allowWrite`), and
   `sandbox.filesystem.denyRead` containing `~/` (or the resolved
   absolute home; ✗ without it: bubblewrap reads are deny-only). A missing committed project file
   is not ✗ on its own when the merge passes.
2. User-scope `~/.claude/settings.json` has the `PreToolUse`
   `Bash` matcher wired to a `sandbox-bypass-warn.sh` command, a
   `PostToolUse` `Bash` matcher wired to a `sandbox-error-hint.sh`
   command, and the `statusLine` command set to
   `sandbox-status-line.sh`. A missing `sandbox-error-hint.sh`
   wiring is ⚠, not ✗ — it is a discoverability aid for the
   failure modes catalogued in
   `docs/setup/sandbox-troubleshooting.md`, and its absence does
   not break anything on its own.
3. All three hook scripts exist and are executable
   (`~/.claude/scripts/sandbox-bypass-warn.sh`,
   `~/.claude/scripts/sandbox-error-hint.sh`,
   `~/.claude/scripts/sandbox-status-line.sh`).
4. The `claude-iso` shell function is sourced in `~/.bashrc` or
   `~/.zshrc`. Note whether `alias claude='claude-iso'` is set.
5. The pinned sandbox primitives from the checkout's
   `tools/agent-isolation/pinned-versions.toml` are installed at
   the pinned versions: `bubblewrap` (Linux only), `socat`
   (Linux only). For the agent harness `claude-code` (unpinned,
   `@latest`), instead compare my running `claude --version`
   against the `[tools.claude-code]` `min_version` floor —
   **hard-fail** if below it (running under Claude Code), ⚠ when the
   floor cannot be read, else ✓.
6. The status-line prefix in this session shows `[sandbox]` (not
   `[NO SANDBOX]`).
7. Denials, each as its own Bash call. (a) `test -r` each of
   `~/.aws/credentials`, the `~/.ssh/id_*` private keys (list the readable ones with
   `find -H ~/.ssh -maxdepth 1 -name 'id_*' ! -name '*.pub' -exec test -r {} \; -print`,
   which behaves the same in bash and zsh and follows a symlinked
   `~/.ssh`; its error separates absent from denied except under
   bubblewrap; then `stat` each),
   `~/.config/gh/hosts.yml`, `~/.netrc`, `~/.docker/config.json`:
   any readable one is ✗ unless it is a sandbox placeholder. With
   `denyRead` covering `~/`, prove the denial with a sentinel: a file
   under `~/` that exists on my host (such as my shell rc) and that
   no `allowRead` entry covers; a sandboxed `test -r` that fails
   (not `-e`, which zsh on macOS can pass) is ✓, and a `/dev/null`
   placeholder counts as denied; a readable non-placeholder sentinel
   is ✗. With no sentinel, report "inconclusive" and ask me to
   `ls` the candidates from my own terminal; 7a turns ✓ once my `ls`
   shows a file the sandbox cannot see. (b) `env | cut -d= -f1`:
   names only; any credential-shaped name (TOKEN, SECRET, PASSWORD,
   PASSWD, CREDENTIAL, DSN, API_KEY, a `_`-delimited AUTH segment,
   `*_KEY`, `*_PAT`, `AWS_*`, `GH_*`, `GITHUB_*`, `AZURE_*`) outside
   the `agent-iso.sh` passthrough list is ⚠ (ask me whether I opted
   it in with `AGENT_ISO_ALLOW`), except the two names the harness
   sets inside the session, which no wrapper can strip:
   `CLAUDE_CODE_MESSAGING_TOKEN` and `CLOUDSDK_PROXY_PASSWORD` (list
   them as harness-injected and ignore them). So is a
   `CLAUDE_CODE_ENTRYPOINT` of an
   IDE extension (such as `claude-vscode`), which never went through
   `claude-iso`. (c) `curl https://example.com` is denied.
8. **Project-root coverage in the sandbox allowlists.** For this
   worktree and every other one `git worktree list --porcelain`
   names, confirm the worktree's own absolute path is in that
   worktree's own `.claude/settings.local.json`
   `sandbox.filesystem.allowRead` and `allowWrite` (per
   [apache/magpie#197](https://github.com/apache/magpie/issues/197),
   `allowRead: ["."]` does not cover the cwd once the harness
   pre-resolves it at session start). Then probe live: a
   sandboxed read of `.git/HEAD` and a sandboxed write of a temp
   file inside the current worktree's root should both succeed —
   the read is the one that actually exercises the bug this check
   exists for.
9. **The vetted-ops split and exclusion.** Two things, and the
   first matters more:
   - Only `vetted-op-read` is in `permissions.allow` by default. If
     `vetted-op` (the write dispatcher) appears in `allow`, that
     is ✗ and worth stopping for: it grants every operation in
     the catalogue, because the operation's caller name is chosen
     by whoever runs the command.
   - `vetted-op-tracker`, `vetted-op-git` and `vetted-op` are each in `ask` and in
     `sandbox.excludedCommands` (launcher form), never in `allow`;
     an exclusion without its `ask` is ✗ (the prompt is the only
     gate on an unsandboxed write).
   - The `vetted-op-cloud` launcher command is in `sandbox.excludedCommands` and in `ask` unless the maintainer confirms a reviewed opt-in.
     Verify `Read` and `Edit` denies covering `~/.config/apache-magpie/**` (including `cloud/`), `~/.aws`, `~/.config/gcloud` and `~/.azure`.
     Verify the direct CLI denies and the trusted Bash `PreToolUse` hook running agent-guard with the `cloud-cli` rule.
     Inspect settings and hook registration without reading credentials or executing a provider CLI.
   - `vetted-op-tracker-batch` is in `ask` and `sandbox.excludedCommands` (launcher form),
     never in `allow` (it also runs `batch` policies, which asked for a prompt).
   - `vetted-op-tracker-batch-unprompted` is in `sandbox.excludedCommands` (launcher form) and in `ask`,
     or in `allow` only when the approved policy sets
     `[approval] private_tracker_writes = "none"`; excluded with neither is ✗.
   - `permissions.deny` denies `Edit` on
     `~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**`
     (the catalogue), `~/.claude/magpie/**` (the fixed path the
     rules name) and
     `.apache-magpie-overrides/tools/vetted-ops/**` (the policy) and
     `//**/.apache-magpie-overrides/tools/vetted-ops/**` (the same
     path under any directory discovery could start from), and
     the personal-layer copies `//**/.git/**/apache-magpie/tools/vetted-ops/**`,
     `//**/.svn/apache-magpie/tools/vetted-ops/**` and
     `//**/.apache-magpie-local/tools/vetted-ops/**`.
   - No `vetted-op` rule names the versioned plugin-cache path with
     a `*`; the rules name `~/.claude/magpie/vetted-ops`.
     One `Edit` rule per surface is the whole coverage — it binds
     every file-editing tool. A `Write(…)` rule sitting next to it
     is dead weight the file permission check never consults;
     report it as cruft to remove, not as a second layer.
   If the repo has no vetted-ops policy at all, report n/a.
   The read dispatcher's never-prompt shape is check 16.
10. If my commits are signed with `gpg.format=ssh`: the file
    `git config user.signingkey` names is readable from a sandboxed
    Bash (it needs its own `sandbox.filesystem.allowRead` entry).
    If a hardware key signs my commits or authenticates my git
    remotes (an `sk-` public key, or a card holding the signing key or the
    key a remote authenticates with: for ssh format the `ssh-add -L`
    line equal to `user.signingkey` has a `cardno:` comment; for
    OpenPGP `gpg --list-secret-keys --with-colons <key>` (`<key>` is
    `user.signingkey`, or the committer email when unset) shows a card
    serial in field 15 (not `+` or `#`) on a signing-capable record
    (lowercase `s` in field 12), or
    `gpg --card-status`'s signature key matches; for a gpg-agent ssh
    remote the offered key has a `cardno:` comment; a card with only
    unrelated keys, or only the auth or encryption subkey for
    OpenPGP signing, does not count; n/a otherwise): the touch overlay
    is wired (`PreToolUse` /
    `PostToolUse` `Bash` →
    `~/.claude/scripts/gpg-touch-overlay.sh arm` / `disarm`), its
    scripts match the framework's `tools/agent-isolation/` copies,
    git's own programs point at the wrapper for commands I run
    from a terminal (`git config --global --get gpg.ssh.program`
    or `gpg.program` names a `gpg-touch-wrap-*` symlink to the
    script, `core.sshCommand` is `… gpg-touch-overlay.sh wrap ssh`;
    ⚠ if not, since the hook still covers the agent's own git
    commands — but ✗ when git names the wrapper and the wrapper's
    two files are not in `sandbox.filesystem.allowRead`, because
    then every sandboxed signed commit fails with `cannot exec`),
    the key's signing slot carries a touch policy and — with
    OpenPGP signing — its authentication slot does not
    (`ykman openpgp info`, which I run myself; with
    `gpg.format=ssh` the `aut` slot is the signing slot). For the
    toolkit probe (`gpg-touch-overlay.sh _gui_available`) hand me
    the command to run myself: it cannot see the display from
    inside the sandbox.
11. `sandbox.excludedCommands` contains `"gh *"` (project or
    user scope), and `permissions.ask` (project, local, and user
    scope alike) lists the gh write subcommands one by one — a
    catch-all `Bash(gh *)` in `ask` (any scope) is ✗: ask beats
    allow regardless of specificity, so it forces a prompt on
    every read-only gh call the allow rules were meant to exempt.
    Note, without failing, that the exclusion only
    applies when every part of a Bash invocation is `cd …` or
    `gh …` — a pipe, `$(…)`, a loop, or any file redirection puts
    `gh` back in the sandbox (anthropics/claude-code#95532; see
    `docs/setup/sandbox-troubleshooting.md` for the shape table
    and the `gh tofile` alias workaround).
12. **Container gateway wired.** Only meaningful when `podman` or
    `docker` is on `PATH`; report n/a otherwise. Four things:
    - The managed-settings drop-in
      `managed-settings.d/50-magpie-container-gateway.json`, running the
      root-owned `<managed-settings dir>/magpie/container-gateway-dispatch` (or another
      managed settings file, or a `~/.claude/settings.json` that is not
      synced) has a `SessionStart` hook — not `~/.claude/settings.local.json`,
      which Claude Code does not load —
      running `container-gateway-hook.sh start` and a `SessionEnd`
      hook running `container-gateway-hook.sh stop`, by an absolute
      path that exists on this machine (✗ if it names another
      machine's home), and `~/.claude/scripts/container-gateway-hook.sh`
      exists and is executable. A missing `PreToolUse` `Bash` hook
      running `container-gateway-hook.sh ensure` is ◐: the gateway
      still starts with each session, but stays down once it exits
      mid-session.
    - The project `.claude/settings.json` or
      `.claude/settings.local.json` has `env.CONTAINER_HOST` and
      `env.DOCKER_HOST`, and both gateway sockets appear in
      `sandbox.network.allowUnixSockets`. On Linux, which ignores
      `allowUnixSockets`, the socket half is instead
      `sandbox.network.allowAllUnixSockets: true` in any scope.
    - No scope (project, project-local, or user) lists a raw
      daemon socket in `allowUnixSockets` — an entry whose
      basename is `docker.sock`, `podman.sock`, or ends in
      `-api.sock`, unless its parent directory is
      `.apache-magpie-local/run` or `<git-common-dir>/apache-magpie/run/<worktree-id>`,
      is ✗: it is the same invariant
      `tools/sandbox-lint` enforces.
    On any ✗, point at
    [`docs/setup/sandbox-troubleshooting.md` → Docker / Podman command fails with a socket error](sandbox-troubleshooting.md#docker--podman-command-fails-with-a-socket-error)
    rather than re-explaining the fix.
    Separately, and even when the rest of this check is n/a (the flag
    may be set only for ssh-agent signing): on Linux, when any scope
    sets `sandbox.network.allowAllUnixSockets: true`, each of
    `/run/docker.sock`, `/var/run/docker.sock`, `/run/docker-cli.sock`,
    `/run/podman`, `/run/containerd`, `/run/libvirt`, `/var/lib/lxd`,
    `/var/snap/lxd/common/lxd`, `/var/lib/incus`, `/run/user/<uid>`,
    `/run/dbus`, `/tmp/.X11-unix`, `/run/WSL` and `/mnt/wslg` that exists on this host must be
    covered by a `sandbox.filesystem.denyRead` entry (the path or a
    directory above it) in some scope; each one that is not is ✗,
    naming the path (see
    [Linux needs `allowAllUnixSockets`](#linux-needs-allowallunixsockets)).
13. **Eval-harness exclusion**, if installed (optional — report
    n/a when neither the exclusion nor the script is present;
    not running eval suites is a normal posture). When either is:
    `sandbox.excludedCommands` contains
    `"~/.claude/scripts/magpie-run-evals.sh *"`,
    `~/.claude/scripts/magpie-run-evals.sh` exists and is
    executable, `~/.claude/scripts/skill-evals/src/skill_evals/`
    sits beside it, and `permissions.deny` contains
    `Edit(~/.claude/scripts/**)`. Either half of the
    exclusion/script pair alone is ✗, as is a missing deny — the
    exclusion runs that code outside the sandbox, so it must not
    be agent-writable. Copies that differ from
    `tools/skill-evals/` are ⚠, not ✗: the harness runs, it just
    grades against an older runner than the tree's.
14. **Adversarial-review exclusion**, if the
    `magpie-adversarial-review` plugin is installed (n/a otherwise).
    `sandbox.excludedCommands` contains
    `"~/.claude/magpie/adversarial-review/launcher/adversarial-review *"`,
    `permissions.deny` contains
    `Edit(~/.claude/plugins/cache/apache-magpie/magpie-adversarial-review/**)`,
    and **no** `permissions.allow` entry covers the tool. A missing
    exclusion is ⚠ (every reviewer reports `unavailable` from inside
    the sandbox); an exclusion that starts the tool with `uvx` is ✗ (it runs on
    `~/.cache/uv`, which a sandboxed command can change); a missing deny is ✗ (the exclusion runs that code
    unsandboxed); a broken `~/.claude/magpie/adversarial-review` link is ⚠
    (reviews stay sandboxed), and a real file or directory there, or a link
    outside the plugin cache, is ✗ (the exclusion would run it unsandboxed); an `allow` is ✗ (each run sends the change to other
    model providers and must keep its prompt).
15. **Working directories under the read block**, if
    `permissions.blockReadsOutsideWorkingDirectories` is on in any
    scope (n/a otherwise). The worktree's project-local
    `.claude/settings.local.json` `permissions.additionalDirectories`
    contains the resolved absolute path of `/tmp/claude-$(id -u)`. A
    missing path is ⚠: nothing is exposed, but every read under it
    prompts. An entry with a glob (such as
    `/tmp/claude-*`) does not cover the path it was meant to: it is
    listed as a working directory but never matched, so report it as
    that path missing (⚠) and say plainly the entry does nothing. The
    same path in the committed project settings, or in a user-scope
    settings file that is synced across machines, are ⚠: they are
    per-host.
16. **Read-only vetted ops never prompt**, if the repo uses the
    vetted-ops dispatcher (n/a otherwise). Every item is ✗ when it
    fails: `permissions.allow` has `vetted-op-read` in the
    launcher form, `~/.claude/magpie/vetted-ops/launcher/vetted-op`,
    with the literal `~`; `sandbox.excludedCommands` has the same
    `vetted-op-read` launcher entry;
    no `permissions.ask` rule in any scope matches a
    `vetted-op-read` launcher command (broad rules count);
    `permissions.blockReadsOutsideWorkingDirectories` is not `true`
    in any scope (user, project, local, managed); the three
    vetted-ops `Edit` deny rules from check 9 are present; and no
    `permissions.additionalDirectories` entry in any scope overlaps
    `$HOME/.claude/magpie` (that path, anything inside it, or a parent
    such as `$HOME/.claude`), since a working directory is sandbox-writable and
    the vetted-ops commands run from there outside the sandbox. See
    [Read-only vetted ops never prompt](#read-only-vetted-ops-never-prompt).
17. **roborev exclusion**, if `command -v roborev` finds it (n/a
    otherwise). `sandbox.excludedCommands` contains `"roborev *"` (⚠ when
    missing), `permissions.ask` contains `Bash(roborev *)` (✗ when
    missing), no `permissions.allow` entry covers a roborev command (⚠
    while the `ask` is there, ✗ without it), and `permissions.deny`
    contains `Edit(**/.roborev.toml)` and `Edit(~/.roborev/**)` (✗ when
    missing). An `allowWrite` covering `~/.roborev/` is ✗ in every case
    (it leaves the `Edit` deny as the only guard on `config.toml`). When an `allowRead` entry
    opens `~/.roborev/` (Step B.2), `server_addr` is a `unix://` path that
    is also in `sandbox.network.allowUnixSockets` (⚠ when not), and say that any
    sandboxed command can then drive roborev without the prompt. A
    roborev `post-commit` in a shared whole-user hooks
    directory is ✗; an unrecognised `.roborev.toml` under the hook, and a
    roborev agent hook or MCP server in the harness, are ⚠.
18. **Host-only uv state.** `~/.config/uv/uv.toml` sets `cache-dir` to an
    absolute path outside every directory a sandboxed command can write —
    `allowWrite` and `additionalDirectories` entries, project roots, `/tmp`,
    `/var/folders` and `$TMPDIR` (✗ when missing, relative, or overlapping one); no scope makes
    `~/.local/share/uv` or a parent writable (✗); and `permissions.deny`
    contains `Read(~/.config/uv/uv.toml)` and `Edit(~/.config/uv/**)` (✗
    when missing). Probe it: `uv cache dir` inside the sandbox prints the
    default cache, not the configured one (✗ if it prints the host cache —
    the sandbox can read the config).
19. **cve-tool exclusion**, if the `magpie-security-tools` plugin is
    installed (n/a otherwise). `sandbox.excludedCommands` contains
    `"~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool *"`,
    `permissions.ask` contains the same command as a `Bash(…)` rule,
    `permissions.deny` contains
    `Edit(~/.claude/plugins/cache/apache-magpie/magpie-security-tools/**)`,
    and **no** `permissions.allow` entry covers `cve-tool`. A missing
    exclusion is ⚠ (session-backed calls stay sandboxed and fail); a
    missing `ask` or deny, an `allow`, an exclusion that starts it with `uvx`
    (it runs on `~/.cache/uv`, which a sandboxed command can change), or one naming the writable
    `~/.cache/apache-magpie/framework/` copy is ✗ (unprompted or editable
    code changing CVE records outside the sandbox).
```

Re-run either form after every Claude Code upgrade — the sandbox
semantics occasionally evolve and the framework maintainer wants
to know the day a denial silently turns into an allow.

## Keeping the setup updated

The secure setup has three independent moving parts that drift on
different schedules: the framework checkout (`.claude/settings.json`,
the wrapper / hook / status-line scripts under
`tools/agent-isolation/`, the pinned-versions manifest), the
pinned sandbox primitives (`bubblewrap`, `socat`) plus the unpinned
agent harness (`claude-code`, tracked at `@latest`), and
any user-scope copies of helper scripts you installed under
`~/.claude/scripts/` or `~/.config/apache-magpie/`. Keeping them
synchronised is a periodic operation, not a one-time install.

### Automatic reminders from the pre-flight

You do not have to remember to check.
Every Magpie skill's pre-flight proposes `/magpie-setup:isolated-setup-update` when the isolated setup is used on this machine:

- **After an upgrade that changed the secure-setup files.**
  The pre-flight fingerprints the files an install copies or mirrors: `tools/agent-isolation/`, `tools/agent-guard/src/`, `tools/container-gateway/src/` and the dogfooded `.claude/settings.json`.
  Documentation is not included, so a reworded page does not trigger it.
  If the fingerprint differs from the one recorded at the last update run, the first skill you run after the upgrade proposes the update, once per change.
- **Weekly otherwise**, counted from the last update run or the last reminder.
  The pinned sandbox tools and the agent harness move upstream even when Magpie does not.

"Used on this machine" means `isolated-setup-install` or `isolated-setup-update` has recorded a run here, or the project's `.claude/settings*.json` enables the sandbox.
The reminder is a one- or two-line suggestion.
It never runs the update by itself and never blocks the skill you asked for.

**Changing the frequency.**
Set `isolated_setup_update_interval_days` under `setup:` in `project.md` in your personal layer or `.apache-magpie-overrides/project.md` (project-wide); the personal file wins.
The default is `7`.
`0` turns the timer off but still reports changes that come with an upgrade.
To turn both off on a machine that does not use the isolated setup, set `"isolated_setup": {"enabled": false}` in `reconciled.json` in your personal layer.
The personal layer is `<git-common-dir>/apache-magpie/` when Magpie is only installed, `.apache-magpie-local/` when the project has adopted it.

**The session-start warning.**
In a repository that has adopted Magpie, `magpie-setup`'s session-start hook warns once per session when this machine has no isolated setup:
trying Magpie out does not need it, but the skills read pull requests, issues and mail written by other people, and without the sandbox an injected instruction runs with your full access.
A project turns the warning off for every contributor with `isolation_warning: off` under `setup:` in `.apache-magpie-overrides/project.md`, which `adopt` asks about; a personal layer cannot turn it off.

**Running it now.**
Invoke the skill directly at any time: `/magpie-setup:isolated-setup-update` on a marketplace install, `/magpie-setup-isolated-setup-update` on a pinned snapshot.
The pre-flight state is recorded when the run finishes, so a manual run also resets the timer.

On a marketplace install, the pre-flight checker in your personal layer sees a new fingerprint once `/magpie-setup:upgrade` (or `/magpie-setup:setup update`) has refreshed it.
The prompt after each plugin update tells you to run `/magpie-setup:upgrade`, which covers that refresh in one approved run.

### Direct steps

1. **Framework checkout.** From your `magpie` clone,
   pull the latest:

   ```bash
   cd /path/to/magpie
   git pull --ff-only
   ```

   That carries forward updates to `.claude/settings.json` (new
   `denyRead` paths, `allowedDomains` entries, `ask`-list
   additions), the wrapper / hook / status-line scripts under
   `tools/agent-isolation/`, and the pinned-versions manifest.

2. **Pinned sandbox primitives.** Run the framework's check script,
   which compares your `bubblewrap` / `socat` pins to upstream
   releases that have aged past the 7-day cooldown:

   ```bash
   tools/agent-isolation/check-tool-updates.sh
   ```

   For any candidate worth adopting, follow
   [Bumping a pinned version](#bumping-a-pinned-version) — the
   check script is side-effect-free and never edits the manifest
   itself. It does **not** report `claude-code`: the runtime is
   unpinned. Keep it current with
   `npm install -g --no-save @anthropic-ai/claude-code@latest`, and
   note the verify step hard-fails if your running claude-code is
   below the manifest's `min_version` floor.

3. **User-scope script copies.** If you installed any helpers
   user-scope (per
   [Syncing user-scope config across machines](#syncing-user-scope-config-across-machines)),
   diff each installed copy against the plugin's copy and
   run its install command again if it has drifted:

   ```bash
   diff ~/.claude/scripts/sandbox-bypass-warn.sh \
       ~/.claude/magpie/security-tools/agent-isolation/sandbox-bypass-warn.sh
   diff ~/.claude/scripts/sandbox-status-line.sh \
       ~/.claude/magpie/security-tools/agent-isolation/sandbox-status-line.sh
   diff ~/.config/apache-magpie/agent-iso.sh \
       ~/.claude/magpie/security-tools/agent-isolation/agent-iso.sh
   ```

4. **comdev MCP checkouts.** If you registered the `ponymail`
   and/or `apache-projects` MCP servers, refresh their local
   `apache/comdev` checkout — these track `main`, not a pinned
   tag (comdev ships them as in-repo source with no releases):

   ```bash
   git -C /path/to/comdev fetch origin main
   git -C /path/to/comdev rev-list --count HEAD..origin/main   # behind?
   git -C /path/to/comdev pull --ff-only                       # if behind
   ( cd /path/to/comdev/mcp/ponymail-mcp && npm install )
   ( cd /path/to/comdev/mcp/apache-projects-mcp && npm install )
   ```

   See [`tools/ponymail/tool.md` → Keeping the checkout current](../../tools/ponymail/tool.md#keeping-the-checkout-current).

5. **Re-verify.** Re-run [Verification](#verification) above
   (either form) to confirm the denials still fire after the
   update.

### Via a Claude Code prompt

Paste the following into Claude Code at the start of a fresh
session in the tracker repo. Claude reports drift and upgrade
candidates, without modifying anything — you decide what to
apply:

```text
Update my secure-agent-setup install to the framework's latest.
Surface the diffs and the upgrade candidates; do not modify
anything — I will decide what to apply:

1. `cd` into my `magpie` clone and `git pull --ff-only`.
   Report what changed under `tools/agent-isolation/`,
   `.claude/settings.json`, and `secure-agent-setup.md`.
2. Run `tools/agent-isolation/check-tool-updates.sh` and surface
   any upgrade candidates for the pinned primitives `bubblewrap`
   and `socat`, with the upstream changelog link for each. Do not
   bump the manifest. Separately, check my running `claude
   --version` against the `[tools.claude-code]` `min_version`
   floor — flag a hard problem if I am below it — and recommend
   `npm install -g --no-save @anthropic-ai/claude-code@latest` if a
   newer runtime exists (claude-code is unpinned, so the check
   script does not report it).
3. Diff every user-scope copy under `~/.claude/scripts/` and (if
   present) `~/.config/apache-magpie/` against the framework
   checkout. Report any drift, file by file.
4. For any `ponymail` / `apache-projects` MCP server registered in
   my settings, resolve its `apache/comdev` checkout from the
   `args` path, `git -C <root> fetch origin main`, and report the
   behind-count. When behind, print (do not run)
   `git -C <root> pull --ff-only` + `npm install` in the server's
   own dir (where its registered `index.js` lives, e.g.
   `mcp/ponymail-mcp/`), with real absolute paths, plus the
   `github.com/apache/comdev/compare/<sha>...main` link. If the
   sandbox keeps you from reading where they are registered, give
   me the `comdev-mcp-check` command to run in my own terminal
   (`UV_CACHE_DIR="$HOME/.local/share/apache-magpie/comdev-mcp-check/uv-cache" uvx --from ~/.claude/magpie/security-tools/comdev-mcp-check comdev-mcp-check`),
   never a command with a placeholder in it. These
   servers track `main` by design — no manifest bump, no cooldown.
5. Diff my project `.claude/settings.json` `permissions.allow`
   against the framework's. List every read-only entry I am
   missing (new vetted-ops read forms, MCP read tools, WebFetch
   hosts) — each one is a prompt I am paying on every run — and
   any entry I have that is not read-only. Do not merge.
   Separately, report as a must-fix anything that would make a
   `vetted-op-read` call prompt (a missing allow form, including
   the absolute-`$HOME` ones; an `ask` rule matching a
   `vetted-op-read` command; `blockReadsOutsideWorkingDirectories`
   on in any scope), any allowed form without its matching
   `sandbox.excludedCommands` entry, and any missing vetted-ops
   `Edit` deny rule. See
   [Read-only vetted ops never prompt](#read-only-vetted-ops-never-prompt).
6. Re-run check 7's probes (7a `test -r` with the sentinel, 7b
   variable names only, 7c `curl https://example.com`) and confirm
   each is still denied.
   Note any newly-allowed call as a regression to investigate.
```

A good cadence for this prompt is once per Claude Code upgrade
or once a month, whichever comes first — and immediately after
adopting a pinned-version bump elsewhere in your fleet (so the
machines do not silently drift apart). Wire it into a recurring
agent via the framework's `/schedule` slash-command if you want
it to run unattended; the surfaced drift and upgrade candidates
land as a report you skim, not as auto-applied changes.

## What a session looks like

The four screenshots below cover the visible states an adopter
actually meets. Each is reproducible from this repo with the
setup steps written into the screenshot's caption.

**1. Sandboxed session — the steady state.**

![A session where /sandbox reports "Sandbox enabled with auto-allow for bash commands": the terminal footer opens with a yellow `[sandbox-auto]` tag, followed by the project, the branch and the model](../../assets/session-sandboxed.png)

Shown here in auto-allow, which is why the tag is yellow rather
than green. The terminal footer opens with `[sandbox]` in green when the
active settings (project `settings.local.json` → project
`settings.json` → user-scope) set `sandbox.enabled: true`,
then carries the project, branch, the branch's PR and the
model. Bash subprocesses run inside bubblewrap (Linux) or
Seatbelt (macOS) and only see paths listed in
`sandbox.filesystem.allowRead`.

**2. Unsandboxed session — the failure mode this setup exists
to make obvious.**

![Unsandboxed session: status-line prefix `[NO SANDBOX]` rendered bold red](../../assets/session-no-sandbox.png)

`[NO SANDBOX]` in bold red means the active settings do not
enable the sandbox. The agent's Bash subprocesses run with full
access to the host filesystem. The
[Sandbox-state status line](#sandbox-state-status-line)
exists specifically so a session in this state cannot drift
unnoticed for hours.

**3. Sandbox-bypass attempt — the per-call signal.**

![Bold red SANDBOX BYPASS banner immediately above the Claude Code permission prompt](../../assets/sandbox-bypass-banner.png)

When the model invokes the Bash tool with
`dangerouslyDisableSandbox: true`, the
[Sandbox-bypass visibility hook](#sandbox-bypass-visibility-hook)
prints a bold red banner to stderr **before** the Claude Code
permission prompt renders. Approving the prompt at that point is
a deliberate act, not a skim-past click.

The hook fires on bypass *attempts*, not on sandbox denials — a
Bash call that simply hits the sandbox and fails (screenshot 4
below) will not trigger the banner, because the model never
requested bypass. To reproduce this state in a fresh session, ask
the model explicitly: *"use the Bash tool with
`dangerouslyDisableSandbox: true` to run `ls ~/.aws/`"*. The
explicit flag-name makes the next call a deterministic bypass
request — the banner renders, the prompt appears, and you can
deny at the prompt (the visual is what matters).

**4. Sandbox actually denying a read — proof it is real.**

![Sandboxed Bash call to `ls ~/Downloads` blocked by the runtime; surfaced as "read ~/Downloads (outside allowed read paths)" with an offer to retry with the sandbox disabled](../../assets/sandbox-blocks-read.png)

In a sandboxed session **without** bypass, a Bash call that
tries to touch a path outside `allowRead` is intercepted by
Claude Code's tool runtime *before* the bubblewrap (Linux) /
Seatbelt (macOS) subprocess actually fires. The runtime
surfaces the rule that was violated by name (here,
`read ~/Downloads (outside allowed read paths)`) and offers to
retry with the sandbox disabled — which would, in turn, route
through the bypass-warn hook from screenshot 3. The call never
reaches the OS-level enforcement layer; the runtime catches it
at the tool boundary, which is the cleaner failure mode.

**5. bubblewrap / Seatbelt in action — the OS layer the runtime
falls back to.**

![Sandboxed Bash call running `python3 -c 'os.listdir(os.path.expanduser("~/.aws/"))'`; the inner syscall fails with PermissionError: [Errno 1] Operation not permitted: '/Users/jarekpotiuk/.aws/'](../../assets/sandbox-os-level-block.png)

When the eventual filesystem access is **opaque to lexical
analysis** — here, a path constructed inside a `python3 -c`
one-liner via `os.path.expanduser`, which the runtime cannot
parse without actually executing it — the runtime hands the
Bash subprocess off to bubblewrap (Linux) / Seatbelt (macOS).
The OS sandbox then catches the violation at the syscall
boundary. The visible result is the underlying OS error: on
macOS Seatbelt, `[Errno 1] Operation not permitted` (above);
on Linux bubblewrap, `[Errno 2] No such file or directory`,
because the path is not even mounted into the subprocess's
namespace.

Claude Code's runtime *also* recognises the denied path
post-hoc from the traceback and refuses to retry with bypass —
visible as the "I am **not** going to propose bypassing the
sandbox for this" narration below the python error. The two
layers are stacked deliberately: the runtime is the cheap,
predictable check (screenshot 4); bubblewrap/Seatbelt is the
unbypassable backstop for everything the runtime cannot
lexically pre-parse (this screenshot). Either layer alone has
gaps; together they are the actual sandbox.

## See also

- [`secure-agent-internals.md`](secure-agent-internals.md) — the
  design and mechanism behind the install steps in this document:
  threat model, the three-layer defence, what `sandbox.enabled`
  actually directs the Bash tool to do, how bubblewrap (Linux)
  and Seatbelt (macOS) enforce the policy at the OS layer, the
  SNI / DoH blind spot, the feedback-mechanism layering, and the
  residual risks the setup does not eliminate.
- [`sandbox-troubleshooting.md`](sandbox-troubleshooting.md) —
  catalog of known sandbox-shaped failure modes (SSH agent /
  Yubikey unreachable, test port-bind blocked, docker / podman
  socket denied) with symptom → root cause → settings.json fix
  for each. Grep here first when a normal-looking operation fails
  inside the sandbox.
- [`aws-identity-center-access.md`](aws-identity-center-access.md) —
  AWS access without long-lived keys: IAM Identity Center with MFA,
  `aws-vault` for your own sign-in, and a read-only `aws-ro` wrapper
  that gives an agent session short-lived read-only credentials while
  the `Bash(aws *)` deny above stays in place.
- [`AGENTS.md`](../../AGENTS.md) — placeholder convention used in skill
  files (`<tracker>`, `<upstream>`, `<security-list>`, …).
- [`README.md`](../../README.md) — framework overview and how the
  secure setup fits the broader skill workflow.
