<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Prerequisite: install Magpie from your agent's marketplace](#prerequisite-install-magpie-from-your-agents-marketplace)
  - [The recommended baseline](#the-recommended-baseline)
  - [Claude Code](#claude-code)
  - [OpenAI Codex CLI](#openai-codex-cli)
  - [VS Code / GitHub Copilot](#vs-code--github-copilot)
  - [Grok Build](#grok-build)
  - [Google Antigravity](#google-antigravity)
  - [Cursor](#cursor)
  - [microsoft/apm](#microsoftapm)
  - [Kiro CLI](#kiro-cli)
  - [Pi](#pi)
  - [Goose](#goose)
  - [JetBrains IDEs](#jetbrains-ides)
  - [Where to go next](#where-to-go-next)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Prerequisite: install Magpie from your agent's marketplace

You do this **once per machine**, for whichever agent you use. It writes
nothing to any repository, your teammates are unaffected, and every other page
in this documentation assumes it is done.

Every path below uses the [`apache/magpie`](https://github.com/apache/magpie)
repository directly as the marketplace. No vendor directory, no account, no
registry sits in between.

The commands follow `stable`, the latest voted release.
To follow the development version instead, put `main` where a command says `stable`.
The `stable` branch starts with release `0.9.0`; until that is out, use `main`.
Release lines and exact releases are in [Stable and development channels](marketplace.md#stable-and-development-channels).

## The recommended baseline

Install `magpie-setup`, `magpie-vetted-ops` and `magpie-utilities`, plus `magpie-agent-guard` where your agent's marketplace offers it:

| Plugin | Why |
|---|---|
| `magpie-setup` | **Install this one first — nothing else installs without it.** It installs, upgrades, configures and adopts the framework, and carries the secure-isolation skills that sandbox your agent. |
| `magpie-vetted-ops` | **Always installed.** The dispatcher the family skills run their GitHub reads and writes through: fixed, checked operations instead of free-form `gh` commands. Not a family and no skills of its own, so it adds no always-on context. |
| `magpie-agent-guard` | The deterministic pre-execution guard — a hook that inspects each shell command before it runs and denies the dangerous shapes outright. Not a family; a safety net under everything else. |
| `magpie-utilities` | `list-skills` and the rest of the small tools you reach for when you want to know what is actually installed. |

These four are exactly the **floor** a Claude Code project commits when it adopts Magpie.
Taking the available baseline plugins yourself is taking what a project would recommend to every contributor.
Then add families against a problem you have today —
[What each family solves](../quick-start/families.md) is the menu — and run the
[secure-agent setup](../quick-start.md#step-3--isolate--guard), which is
part of setting up rather than a later hardening pass.

## Claude Code

Add the marketplace, then install the baseline and whichever families you want:

```text
/plugin marketplace add apache/magpie@stable
/plugin install magpie-setup@apache-magpie
/plugin install magpie-vetted-ops@apache-magpie
/plugin install magpie-agent-guard@apache-magpie
/plugin install magpie-utilities@apache-magpie
/plugin install magpie-pr-management@apache-magpie
/plugin install magpie-security-tools@apache-magpie
```

The pattern is `/plugin install magpie-<family>@apache-magpie`.
`magpie-security-tools` carries the framework tools the family skills run (`<framework>/tools/<tool>`); every family that runs one needs it, whatever its name says. Confirm what
landed with `/plugin`.

For the development version, add the marketplace from `main` instead:
`/plugin marketplace add apache/magpie@main`.

**Turn auto-update on — it is off by default here.** Claude Code enables
auto-update for its own official marketplaces, but *third-party* marketplaces,
which `apache-magpie` is, start with it **disabled**. Left alone, your installed
copy never moves: `claude plugin update` answers *"already at the latest
version"* however many releases have come out since, because the check compares version
strings and nothing refreshed the catalogue. Enable it once:

1. run `/plugin`
2. go to **Marketplaces**
3. select **apache-magpie**
4. choose **Enable auto-update**

Claude Code then refreshes the catalogue and updates installed plugins in the
background shortly after each session starts, and tells you to run
`/reload-plugins` if anything moved. Administrators can turn it on for everyone
by setting `"autoUpdate": true` on the marketplace's `extraKnownMarketplaces`
entry in managed settings.

If you would rather stay manual, the equivalent is two commands, and the first
is the one people forget:

```bash
claude plugin marketplace update apache-magpie
claude plugin update magpie-setup@apache-magpie
```

Updating brings in the new skills.
It does not check your project against them.
Magpie does that when you next run a skill:
each skill checks whether it changed since the project was last reconciled,
and the first run after an upgrade proposes any fixes your configuration or overrides now need.
To run the whole check at once, use `/magpie-setup:setup reconcile`.
See [Reconciliation when a skill first runs after an upgrade](marketplace.md#reconciliation-when-a-skill-first-runs-after-an-upgrade).

**After `magpie-setup` is in, you never have to type these again.** Ask for
the rest in plain language and the setup skill runs the installs for you:

> install the Magpie families for PR review and release management

or call it by name — `/magpie-setup:setup install`. Both take you through the same
picker and the same install. The commands above are the bootstrap, needed only
because nothing is installed yet to hear the request.

## OpenAI Codex CLI

```bash
codex plugin marketplace add apache/magpie@stable
codex plugin add magpie-setup@apache-magpie
codex plugin add magpie-utilities@apache-magpie
```

`magpie-setup` and `magpie-vetted-ops` install by default when you add the marketplace, so their lines are only needed if you removed them.
`magpie-utilities` is not installed by default, so add it explicitly.
`magpie-agent-guard` is available as an optional install in [Magpie's Codex marketplace](../../.agents/plugins/marketplace.json).
See the Codex harness guide for [hook setup](../adapters/harnesses/codex.md#install) and [verification](../adapters/harnesses/codex.md#verify).
Add further families the same way.
Verify with `/plugins` inside Codex, or `codex plugin list` from the shell.

Codex has no auto-update setting for marketplaces, so refreshing is a manual
step — `codex plugin marketplace upgrade apache-magpie` re-pulls the branch you added.
Run it when you want the newer skills; nothing moves on its own.

Once the baseline is in, ask for the rest in plain language — *install the
Magpie families for PR review* — or invoke the skill by name.

## VS Code / GitHub Copilot

Point VS Code's plugin install at the repository URL — it clones the repo and
loads Magpie as an [Agent Plugins 1.0](https://agent-plugins.org/specification)
package:

```text
https://github.com/apache/magpie
```

That URL installs from `main`.

You can also add `apache/magpie` as a plugin marketplace and install individual families from it.
Copilot CLI writes the ref after a `#`, not an `@`:

```bash
copilot plugin marketplace add apache/magpie#stable
copilot plugin install magpie-setup@apache-magpie
```

## Grok Build

Grok Build reads Claude-compatible marketplaces, plugins, and hooks.
When `magpie-agent-guard` is installed from the Apache Magpie marketplace, Grok can use the plugin's bundled `PreToolUse` hook and executable directly.
Do not create an `.apache-magpie/` snapshot or a second project hook merely to reach the marketplace-installed guard.

Grok uses the plugin's `Bash` hook entry, and its second entry for Grok's `monitor` tool.
The shared dispatcher selects the Grok adapter automatically from Grok's camelCase hook payload shape.

```bash
grok plugin marketplace add apache/magpie
grok plugin install magpie-setup@magpie --trust
grok plugin install magpie-vetted-ops@magpie --trust
grok plugin install magpie-agent-guard@magpie --trust
grok plugin install magpie-utilities@magpie --trust
```

Grok installs only the plugins you name, so `magpie-vetted-ops` is listed too.
Add further families the same way.
Grok names the marketplace `magpie`, after the repository.
It asks for trust before it installs a plugin, since a plugin can run hooks, and from the shell `--trust` gives it; without that the install stops.
The guard also needs the `magpie-python` launcher; see [the Grok adapter](../adapters/harnesses/grok.md#marketplace-plugin).

Verify the loaded hook with:

```bash
grok inspect --json
```

Then exercise one harmless allow and one known Magpie denial.
Project-hook trust remains an explicit operator action whenever a repository-local `.grok/hooks/` hook is used.

See [the Grok adapter](../adapters/harnesses/grok.md).

## Google Antigravity

Antigravity replaced Gemini CLI, which Google retired for individual accounts
on 2026-06-18. Install Magpie as an Antigravity plugin from the CLI:

```bash
agy plugin install https://github.com/apache/magpie/tree/stable
```

The repository root is the plugin: Antigravity reads the root `plugin.json`
and the skills under `skills/`, so the whole framework arrives as one plugin
and there is nothing further to pick. Plugins installed in the Antigravity App
sync to the CLI. Verify with `agy plugin list`, or `/plugin` inside a session;
every skill is also a slash command (`/magpie:setup`).

To refresh, run the same install command again, with the same `/tree/<ref>`:
without it, the command installs `main`.
A `#stable` at the end of the URL is ignored and installs `main` too.

Coming from Gemini CLI with the old Magpie extension installed?
`agy plugin import gemini` converts it, but a fresh install from the
repository URL is simpler and carries the current layout.

From then on, ask in plain language — *set up Magpie for this project* — or
name the skill: `Use the magpie-setup skill.`

## Cursor

Cursor reads the repository's Agent Plugins 1.0 manifest. Add Magpie through
Cursor's plugin/skill install flow (Customize → Plugins/Skills) pointing at
`github.com/apache/magpie`.

## microsoft/apm

From your project root:

```bash
apm install apache/magpie --target copilot
```

`apm` installs Magpie for GitHub Copilot only; every other target refuses the package, so use that agent's own section.
It registers the plugin with Copilot and writes an `apm.lock.yaml`; commit it to pin the resolved commit.
There is no auto-update here by design — the lockfile is the point.
Move deliberately by re-running `apm install` and committing the changed lockfile.

To have Dependabot propose updates, pin a release in your own `apm.yml` (`apache/magpie#<tag>`) and enable its beta `apm` ecosystem.
Pin a release newer than 0.1.0, which predates the root `plugin.json`.

```yaml
version: 2
enable-beta-ecosystems: true
updates:
  - package-ecosystem: "apm"
    directory: "/"
    schedule:
      interval: "weekly"
```

## Kiro CLI

Kiro has no `marketplace add`.
The recommended route is the setup snapshot: `setup` writes `.agents/skills/`, which Kiro CLI 3.7.1 or later reads natively, plus the `.kiro/skills/` relay for older CLIs and the IDE.
Alternatively, install the repository as a Kiro Power: `kiro-cli powers install <fresh clone>` in the CLI, or **Import power from repository URL** in the IDE.
The IDE alone can also import one skill, from its real directory URL on a release tag:

```text
https://github.com/apache/magpie/tree/<tag>/plugins/magpie-setup/skills/setup
```

[The Kiro harness guide](../adapters/harnesses/kiro.md#installing-magpie) has the steps, what is verified, and the guard hook wiring.

## Pi

Pi has no marketplace; it installs packages from git, npm or a local path.
The repository root is a Pi package (its `package.json` carries a `pi` key),
so one command, run once per user, installs the skills together with Magpie's
secure setup for Pi — the action guard, the permission rules and the OS sandbox
for bash:

```bash
pi install git:github.com/apache/magpie@stable
```

Install it for the user, never per project: do not add `-l`. Verify with
`pi list`; every skill is also a `/skill:<name>` command. Refresh with
`pi update --extensions`, which follows the branch you installed from, and remove everything with
`pi remove git:github.com/apache/magpie`.
[The Pi harness guide](../adapters/harnesses/pi.md) covers what the extension enforces
and how to verify it.

## Goose

Goose has no marketplace; `goose plugin install` takes a git URL.
The repository root is a Goose plugin (`.goose-plugin/plugin.json` lists the
family skill directories, and `hooks/hooks.json` registers Magpie's guard
hook), so one command, run once per user, installs the skills as
`magpie:<skill>` together with the hook. A second one installs the sandbox
runtime from the committed lockfile into the plugin:

```bash
goose plugin install https://github.com/apache/magpie
npm ci --omit=dev --legacy-peer-deps --ignore-scripts --prefix ~/.agents/plugins/magpie
```

Install it for the user, never into a project's `.agents/plugins/`. Start
Goose through `agent-iso goose`, which runs the whole process in the sandbox
in approve mode. Verify with `goose skills list`. Refresh with
`goose plugin update magpie` followed by the same `npm ci` (the update drops
`node_modules`), and remove everything by deleting `~/.agents/plugins/magpie/`.
Goose's install command takes no ref, so it always installs from `main`.
[The Goose harness guide](../adapters/harnesses/goose.md) covers what the hook and the
sandbox enforce and how to verify them.

## JetBrains IDEs

Nothing extra to install. A JetBrains IDE hosts an agent rather than
distributing skills itself, so you run the install above for the agent you use
inside it — with the Claude Code plugin for JetBrains, the Claude Code commands
from the IDE's Claude Code window.

You only do it once: Claude Code keeps plugin state in a single user-scope
store, so a marketplace added in the terminal is already there in the IDE.

## Where to go next

- [**Quick start**](../quick-start.md) — what to run once the plugins are in.
- [**The Apache Magpie Marketplace**](marketplace.md) — the reference behind
  these commands: which families to pick, how the manifests work, versioning,
  what is verified against a live client and what is not, and the OpenCode
  path, which installs skills directly rather than through a marketplace.
- [**Prerequisites for running framework skills**](../quick-start/prerequisites.md)
  — what individual skills need at run time (a tracker, a mail backend, and so
  on). Separate from this page, and needed only for the skills that use them.
