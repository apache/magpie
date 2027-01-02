<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [The Apache Magpie Marketplace](#the-apache-magpie-marketplace)
  - [Two manifest families: Agent Plugins 1.0 and client-specific](#two-manifest-families-agent-plugins-10-and-client-specific)
  - [Choosing a plugin: which families](#choosing-a-plugin-which-families)
  - [Skill names differ by install method](#skill-names-differ-by-install-method)
    - [Renamed commands](#renamed-commands)
  - [Supported agents](#supported-agents)
    - [Stable and development channels](#stable-and-development-channels)
    - [Claude Code](#claude-code)
    - [OpenAI Codex CLI](#openai-codex-cli)
    - [VS Code and GitHub Copilot](#vs-code-and-github-copilot)
    - [Google Antigravity](#google-antigravity)
    - [Cursor](#cursor)
    - [microsoft/apm (Copilot only)](#microsoftapm-copilot-only)
    - [Kiro (AWS)](#kiro-aws)
    - [OpenCode](#opencode)
    - [Pi](#pi)
    - [Goose](#goose)
    - [JetBrains IDEs (IntelliJ IDEA, PyCharm, GoLand, …)](#jetbrains-ides-intellij-idea-pycharm-goland-)
    - [Not supported](#not-supported)
  - [Auto-install: arriving Magpie-ready](#auto-install-arriving-magpie-ready)
    - [What each harness supports](#what-each-harness-supports)
    - [Claude Code: the default set](#claude-code-the-default-set)
  - [Upgrading Magpie](#upgrading-magpie)
  - [Automatic upgrade detection](#automatic-upgrade-detection)
    - [Reconciliation when a skill first runs after an upgrade](#reconciliation-when-a-skill-first-runs-after-an-upgrade)
  - [Versioning](#versioning)
  - [Verification status](#verification-status)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# The Apache Magpie Marketplace

> [!TIP]
> Just want the commands? They are on one page:
> [**Prerequisite: install Magpie from your agent's marketplace**](marketplace-install.md).
> Read on for the full reference — every supported agent, which families to
> pick, pinning, and updates.

There is **one Apache Magpie Marketplace**, and it is the
[`apache/magpie`](https://github.com/apache/magpie) repository itself. You
add it to your agent, and install plugins from it — one command per agent,
[all of them on the prerequisite page](marketplace-install.md).

No third-party directory, no vendor "official" catalogue, and no account —
the project publishes its own marketplace and you install straight from it.

From 0.2.0 it ships the manifests each major AI coding agent needs to read
it, so the same one marketplace serves all of them; only the command to add
it differs per agent. Installing from it is the **recommended way to install
Magpie**. The [pinned snapshot install](../quick-start/other-install-methods.md) is the fallback
for the cases it does not cover.

> [!IMPORTANT]
> A marketplace install makes the selected skills available to your agent and is complete
> for day-to-day use. What it does **not** set up on its own is the
> repo-side machinery — the committed pin, the gitignored snapshot, drift
> detection, agentic overrides — or the secure-agent setup, which you run
> once as [`/magpie-setup:isolated-setup-install`](../quick-start.md#step-3--isolate--guard).
> When a project wants every contributor pinned to one committed version,
> use the [pinned snapshot install](../quick-start/other-install-methods.md) instead:
> on a machine, the snapshot replaces the marketplace install.

> [!NOTE]
> The **canonical release** of Apache Magpie remains the signed source
> artefact on `dist.apache.org` per the
> [ASF release policy](https://www.apache.org/legal/release-policy.html).
> Marketplace entries are a convenience layer that reference the released
> `X.Y.Z` git tag; they are derived from — not a substitute for — the ASF
> source release.

> [!WARNING]
> **Marketplace/plugin support is still young in most agentic CLIs.**
> [Agent Plugins 1.0](#two-manifest-families-agent-plugins-10-and-client-specific)
> standardised the *package format* in August 2026, but it deliberately
> specifies no install mechanism or marketplace format — so install commands,
> catalog schemas, and the client-specific manifests still change between
> releases (see [Verification status](#verification-status)).
> If a marketplace install breaks, or your agent has no marketplace at all, the
> **pinned snapshot install is always available, universal, and portable**:
> install with `/magpie-setup` from either the **signed SVN release**
> (`dist.apache.org`) or the **GitHub repo** (git tag or branch) — see
> [`install-recipes.md`](../quick-start/other-install-methods.md). That path is **harness-neutral**:
> it wires the skills into *any* agent's directory via the universal
> `.agents/skills/` layout, so it works on **every** agentic CLI — not only the
> ones with a marketplace. Rule of thumb: install from a marketplace whenever
> your agent has one; fall back to the pinned snapshot when it does not, or
> when the project needs one committed version pin.

## Two manifest families: Agent Plugins 1.0 and client-specific

Magpie ships **both** of the manifest shapes an agent may look for, because as
of 2026-08 no single one is read by every client.

**[Agent Plugins 1.0](https://agent-plugins.org/specification)** (published
2026-08-06 by a TSC drawn from Amazon, Cursor, Microsoft, OpenAI, and Vercel;
Google has since joined) is the vendor-neutral standard. A conformant plugin is
a directory with a root [`plugin.json`](../../plugin.json) declaring the
canonical `$schema`, plus skills in `skills/<name>/SKILL.md` and — optionally —
MCP servers in a root `mcp.json`. Magpie's skill tree already had exactly that
layout, so conformance needed **no file moves**: the root `plugin.json` is the
only addition.

**Client-specific manifests** stay alongside it, because the clients that
predate the standard still read their own:

| Manifest | Read by | Why it is still needed |
|---|---|---|
| [`plugin.json`](../../plugin.json) (root) | VS Code, GitHub Copilot (CLI + app + SDK), Google Antigravity, Kiro (as a Power) | The AP1 manifest. VS Code auto-detects the format from the root manifest and treats the `$schema` value as the AP1 marker |
| [`.claude-plugin/plugin.json`](../../.claude-plugin/plugin.json) | Claude Code (also read by VS Code) | Claude Code documents only this path, and AP1's schema is closed — it has no place for the `hooks` block or the `skills` path |
| [`.codex-plugin/plugin.json`](../../.codex-plugin/plugin.json) | OpenAI Codex CLI | Codex documents this as its plugin entry point, with its own `interface` / `apps` / `hooks` fields |
| [`package.json`](../../package.json) (root, `pi` key) | Pi | A Pi package manifest: it names the `skills/` tree and the Magpie extension (guard, permission rules, OS sandbox), and carries the extension's one runtime dependency. Private — Magpie is not published to npm |
| [`.goose-plugin/plugin.json`](../../.goose-plugin/plugin.json) | Goose | Goose reads this path before the root `plugin.json`. It lists the family `plugins/*/skills` directories, because Goose's installer does not copy the root `skills/` symlinks |
| [`hooks/hooks.json`](../../hooks/hooks.json) (root) | Goose | The plugin's `PreToolUse` hook: Magpie's guard and the baseline's deny rules. Antigravity reads only a root `hooks.json`, so it ignores this file |

The manifests do not conflict: they sit at different paths, each client reads
the one it documents, and every one of them points at the same single `skills/`
tree. `tools/dev/check-family-plugins.py` enforces that they all carry the same
version and shared metadata, and that the AP1 manifest stays inside its closed
ten-field schema — a Claude-only key such as `skills` or `hooks` copied into it
is a **fatal** manifest error for an AP1 client, not an ignorable one.

> [!NOTE]
> **AP1 covers skills and MCP servers only.** It deliberately specifies no
> hooks, agents, commands, or marketplace/registry format. So Magpie's
> `SessionStart` upgrade prompt and its marketplace catalogs remain
> client-specific by necessity, not by choice — see
> [Automatic upgrade detection](#automatic-upgrade-detection).

## Choosing a plugin: which families

The framework ships **ten skill plugins**, one per family, and you install as
many as you want. There is no all-in-one plugin: installing everything was
never the advice, because every installed skill costs context on every turn
whether you use it or not.

Two further entries in the catalog are **substrate plugins**, which ship tooling
rather than skills and are installed independently of the choice below
(`magpie-vetted-ops` always — the family skills run on it — and
`magpie-agent-guard` as part of the recommended baseline):
`magpie-agent-guard` (a `PreToolUse` hook that denies shell commands breaking a
hard framework rule) and `magpie-vetted-ops` (a dispatcher for fixed,
policy-scoped forge operations, so a session needs one allowlist entry instead
of a dozen wildcard `ask` rules).
Both run from the installed plugin, so no repository or worktree needs a local copy.
A third, `magpie-security-tools`, carries the framework tools the skills run as
`<framework>/tools/<tool>`: tracker field and rollup edits, CVE JSON and the scan
importer for security; PR, release and contributor-metrics tools; the privacy gate;
setup's permission audit. Despite the historical name it goes with every family that
runs one of them, `magpie-security`, `magpie-setup`, `magpie-pr-management`, `magpie-release-management`, `magpie-contributor-growth`, `magpie-repo-health`, `magpie-issue` and `magpie-utilities`, and so with every marketplace install, since `magpie-setup`
installs by default. Its session hook materialises a copy of
them once per installed version under `~/.cache/apache-magpie/framework/` and points
`~/.cache/apache-magpie/framework/current` at it, which is what `<framework>` means on a marketplace
install. The plugin cache is read-only to a sandboxed command; the copy is not, so the
skills' `uv run --project <framework>/tools/<tool> …` works unchanged (and so does
`uvx --from`). Those commands run sandboxed, so the writable copy grants nothing new.
A command for your own terminal runs outside the sandbox, so the skills give it with the plugin's copy, `~/.claude/magpie/security-tools/<tool>`, instead.
The copy is made with the `magpie-python` launcher in `~/.local/bin`: until that is installed the hook copies nothing and says so when the session starts, so start a new session after you install it.
The hook looks for uv in the system directories, `~/.local/bin`, `~/.cargo/bin`, Homebrew, Linuxbrew, MacPorts and the Nix profile, not on the session's `PATH`.
The hook writes only through real directories you own, so it leaves the copy (or `~/.claude/magpie/security-tools`) alone, and says so when the session starts, when a directory on the way, such as `~/.cache`, is a symbolic link.
If you made that link on purpose (a cache on another disk, say), list its exact path in `MAGPIE_TRUSTED_SYMLINK_DIRS` (colon-separated) in the environment the agent starts with, for example `export MAGPIE_TRUSTED_SYMLINK_DIRS="$HOME/.cache"` in your shell profile; the link must lead to a directory you own.
An opened project's settings can set the variable too, so it never applies at or under `~/.claude`: `~/.claude/magpie/security-tools` is what commands outside the sandbox run from, and the directories on its way must be real ones.
It does not carry the secure-setup and framework-development tools
(`tools/agent-isolation`, `tools/sandbox-lint`, `tools/skill-and-tool-validator`):
the pages that run them say so, and they need a framework checkout or a pinned snapshot.
Grok Build can consume the existing Claude-compatible `magpie-agent-guard` plugin hook.
The dispatcher selects the Grok protocol from the incoming hook payload shape.
Neither substrate plugin adds always-on skill context. Pick based on the trade-off between install simplicity and
always-on token cost (each installed skill advertises a short description to
the model on **every** turn — see ["always-on" cost](../mode-economics.md#always-on-skill-tokens)).

Install only the families you use, and the always-on cost stays proportional
to them: `magpie-security` ≈ 2.1k tokens, `magpie-pairing` ≈ 0.3k. Mixing is
the normal case — e.g. `magpie-release-management` + `magpie-security` and
nothing else. Adding a family later is one more install.

`magpie-setup` is the exception: it installs by default wherever a catalogue
can say so, because it is the floor everything else is managed from.

| Family plugin | Skills | ~Always-on tokens |
|---|---|---|
| `magpie-security` | 16 | ~2.1k |
| `magpie-setup` | 13 | ~1.7k |
| `magpie-release-management` | 11 | ~1.6k |
| `magpie-pr-management` | 10 | ~1.7k |
| `magpie-issue` | 9 | ~1.5k |
| `magpie-repo-health` | 11 | ~2.0k |
| `magpie-utilities` | 8 | ~1.1k |
| `magpie-contributor-growth` | 9 | ~1.4k |
| `magpie-mentoring` | 5 | ~0.9k |
| `magpie-pairing` | 2 | ~0.3k |

> [!NOTE]
> **How the token column is measured.** An installed skill advertises its
> frontmatter `name`, `description` and `when_to_use` to the model on every
> turn; the body of `SKILL.md` costs nothing until the skill is actually
> invoked. The figures above are that advertised surface at ~4 characters per
> token, as defined in
> [Always-on skill tokens](../mode-economics.md#always-on-skill-tokens). Regenerate them
> with `magpie-python tools/dev/estimate-skill-tokens.py`; both the counts and the
> token figures are enforced against the live frontmatter by
> `tools/dev/check-doc-sync.py`, so a stale number fails the build.

Release-time AP1 family packages can be materialised outside the repository:

```bash
magpie-python tools/dev/check-family-plugins.py --materialize-dir <output-dir>
```

That writes one self-contained `magpie-<family>/` directory per family, each with a closed-field Agent Plugins 1.0 `plugin.json` inherited from the root manifest's version and shared metadata plus real copies of that family's skills and no symlinks.
It also writes `.agents/plugins/marketplace.json` at the output root, listing every materialised package with local paths.
The catalogue installs `magpie-setup` by default and leaves every other family `AVAILABLE`, so the output directory is itself a Codex CLI marketplace where `magpie-setup` arrives installed and adding the rest stays opt-in. Substrate plugins such as `magpie-vetted-ops` stay out of this artefact (tracked in [#1087](https://github.com/apache/magpie/issues/1087)):

```bash
codex plugin marketplace add <output-dir>
codex plugin add magpie-issue@apache-magpie-families
```

The output is regenerable release content, never committed source; distributing these packages as an AP1 convenience artefact stays tracked in [#1087](https://github.com/apache/magpie/issues/1087).

Skills are invoked under the installing plugin's namespace — e.g.
`/magpie-release-management:vote-tally`.

A family plugin owns its skills as **real directories** under
`plugins/magpie-<family>/skills/`. The flat `skills/<skill>` tree every path in
this repository has always used is the mirror: each entry is a symlink pointing
back into the plugin that owns it. Nothing is vendored and no skill exists
twice — [PRINCIPLES §14](../../PRINCIPLES.md#14-one-easy-install-that-upgrades-and-reconciles-never-vendored-copies) holds.

> [!IMPORTANT]
> **The direction matters, and it was measured, not inferred.** It used to run
> the other way: the plugin's `skills/<skill>` was a symlink out to the shared
> tree. Agent Plugins 1.0 §4.1 says a client must reject a path resolving
> outside the plugin root, so the families were documented as a Claude Code
> feature. Installing one on Codex showed something worse than a rejection:
> Codex installs the plugin, reports success, and ships **zero skills**, with
> no error to diagnose. It also drops symlinks *wherever* they resolve —
> including inward ones §4.1 permits. A family plugin therefore has to be
> self-contained, which is what reversing the direction achieves. Measured on
> real clients: on Codex `magpie-security` installs all fifteen of its skills
> and `magpie-setup` all nine.

> [!IMPORTANT]
> **Windows.** The flat `skills/<skill>` mirror relies on git symlinks. Git for
> Windows does **not** materialise real symlinks unless `core.symlinks` is
> enabled *and* the account may create them (Windows Developer Mode, or an
> elevated shell) — otherwise the clone writes each one as a plain text file.
> The **installed plugins are unaffected**, because a family plugin carries its
> skills as real directories; only a Windows *clone of this repository* needs
> `git config --global core.symlinks true` + Developer Mode. macOS and Linux
> are unaffected either way.

**Build a local AP1 convenience ZIP.** To prepare a ZIP for testing distribution, run from the verified, extracted source release
(or a clean checkout of its tag), using the recorded source epoch:

```bash
magpie-python tools/dev/package-family-plugins.py \
  --epoch "$SOURCE_DATE_EPOCH" -o /tmp/apache-magpie-ap1-families.zip
uv run --project tools/reproducible-archive repro-archive check \
  /tmp/apache-magpie-ap1-families.zip --epoch "$SOURCE_DATE_EPOCH"
```

The helper materialises into a fresh temporary directory and packs it using
the reproducible archive writer, including the source `LICENSE` and `NOTICE`.
It refuses to overwrite an existing output or to write within the source tree.
The ZIP has an `apache-magpie-<version>-ap1-families/` top-level directory,
with the version taken from `pyproject.toml`.
The extracted top-level directory includes the generated local Codex catalogue
described above; its relative paths and setup-only default policy are unchanged.
The ZIP itself is not a marketplace or an install URL.
This is a local convenience build, not the signed source release.
It neither changes the release vote nor publishes anything; distribution and
live AP1 client installation remain tracked in [#1087](https://github.com/apache/magpie/issues/1087).

## Skill names differ by install method

The **same skill** is invoked by a **different name** depending on how you
installed it. Each skill's frontmatter `name:` is its **plugin directory name**
(`vote-tally`, `issue-triage`, `setup`); the family plugin adds its namespace
with a colon, while the portable `/magpie-setup:setup` install puts a `magpie-` prefix
on the **directory** it installs the skill under.

| Skill (flat `skills/` name) | Portable — `/magpie-setup` snapshot | Marketplace — family plugin |
|---|---|---|
| `release-vote-tally` | `/magpie-release-vote-tally` | `/magpie-release-management:vote-tally` |
| `security-issue-triage` | `/magpie-security-issue-triage` | `/magpie-security:issue-triage` |
| `setup` | `/magpie-setup` | `/magpie-setup:setup` |

Why the difference:

- **Marketplace install** — the **plugin name** is the namespace, applied with a
  **colon**: `/<plugin>:<name>`. Claude Code and Codex take `<name>` from the
  frontmatter `name:`, VS Code from the directory; the two are the same by
  construction, so every harness shows `/magpie-<family>:<alias>`.
- **Portable install** (`/magpie-setup` snapshot) — the `setup` skill symlinks
  each framework skill under a `magpie-<flat-name>` directory (e.g.
  `skills/release-vote-tally/` → `magpie-release-vote-tally`). Claude Code and
  VS Code name a repository skill after its directory, so it is invoked as a
  **single hyphenated token**, `/magpie-<flat-name>`; the prefix keeps framework
  skills from clashing with the adopter's own. The listing shows **shorter
  names** than the command, though: Claude Code uses a repository skill's
  frontmatter `name:` as its display label, so the `/` menu shows
  `vote-tally` beside `/magpie-release-vote-tally` — the same for a
  self-adopted framework checkout. Harnesses that name skills by
  frontmatter instead show the alias there: Codex as `magpie-<family>:<alias>`
  (it resolves the symlink back to the family plugin that owns the skill),
  Antigravity as the bare alias, and Pi as `/skill:<alias>`.
- **Why the aliases.** `magpie-security` + `security-issue-triage` would read
  `/magpie-security:security-issue-triage`, saying "security" twice. <!-- allow-stutter -->
  The family plugin owns each skill as a real directory named by the alias, and
  the flat `skills/<name>` tree mirrors it back with the family prefix kept.
  The rule lives in `plugin_alias()` in
  [`tools/dev/check-family-plugins.py`](../../tools/dev/check-family-plugins.py),
  which also requires every alias to be unique across **all** families —
  Antigravity registers skills by `name:` as slash commands in one flat namespace, which is why the
  pull-request family's are `pr-triage` and `pr-stale-sweep` rather than a
  second `triage` and `stale-sweep`. `check-doc-sync.py` fails any doc that
  invokes a stuttering form, and the skill validator fails any `name:` that
  differs from its directory, as the Agent Skills specification requires.

**Which form the docs use.** Magpie's user-facing docs — the
[quick start](../quick-start.md), the family READMEs, the top-level README —
use the **family-plugin** form, because a marketplace install is the
recommended path. The skills themselves refer to each other by **bare skill
name** rather than any slash command, since a skill cannot know which way the
reader installed it. If you are on the snapshot install, translate
`/<plugin>:<alias>` to the single token `/magpie-<directory-name>` using the
table above — note it is the **directory** name, not the alias.

### Renamed commands

These skill renames keep the family plugins unchanged. Existing config filenames such as `pr-management-quick-merge-config.md` and `mentoring-config.md` remain valid.
In a copied `mentoring-config.md`, change `mentoring_invocation_command` from `/magpie-pr-management:mentor` to `/magpie-pr-management:thread-mentor`, or the mentoring sweep invokes a command that no longer exists.

| Old marketplace command | New marketplace command | Old portable command | New portable command |
|---|---|---|---|
| `/magpie-pr-management:mentor` | `/magpie-pr-management:thread-mentor` | `/magpie-pr-management-mentor` | `/magpie-pr-management-thread-mentor` |
| `/magpie-pr-management:quick-merge` | `/magpie-pr-management:merge-candidates` | `/magpie-pr-management-quick-merge` | `/magpie-pr-management-merge-candidates` |
| `/magpie-repo-health:dependency-audit` | `/magpie-repo-health:dependency-vulnerability-audit` | `/magpie-dependency-audit` | `/magpie-dependency-vulnerability-audit` |

Per-skill override files follow the new flat names.
Rename existing personal or committed overrides from `pr-management-mentor.md`, `pr-management-quick-merge.md`, or `dependency-audit.md` to `pr-management-thread-mentor.md`, `pr-management-merge-candidates.md`, or `dependency-vulnerability-audit.md`, respectively.
Update custom vetted-ops caller allowlists to the same new flat names.
Then approve the edited policy again: reads run only under the approved copy in `~/.config/apache-magpie/vetted-ops/`, and until it carries the new names they are refused.
The runtime `pr-management mentor` and `pr-management quick-merge` tool commands are unchanged.

## Supported agents

Every agent below adds the **same** Apache Magpie Marketplace — the
[`apache/magpie`](https://github.com/apache/magpie) repository. What differs
is only the command each one uses to add it and the manifest it reads.
Follow a release ref, or track `main` for the latest development build: see [Stable and development channels](#stable-and-development-channels).

Quick reference:

| Agent | One-liner | Manifest in this repo |
|---|---|---|
| **Claude Code** | `/plugin marketplace add apache/magpie@stable` → `/plugin install magpie-setup@apache-magpie` | `.claude-plugin/marketplace.json` + `.claude-plugin/plugin.json` |
| **OpenAI Codex CLI** | `codex plugin marketplace add apache/magpie@stable` → install `magpie-setup` | `.agents/plugins/marketplace.json`; per plugin root, whichever manifest [resolution](#which-manifest-codex-reads) picks |
| **VS Code / GitHub Copilot** | install straight from the repo URL `https://github.com/apache/magpie`, or add it as a plugin marketplace | root `plugin.json` (AP1), `marketplace.json` (repo root) |
| **Google Antigravity** | `agy plugin install https://github.com/apache/magpie/tree/stable` | root `plugin.json` + `skills/` |
| **Cursor** | add via the plugin/skill install flow pointing at the repo | root `plugin.json` (AP1) |
| **microsoft/apm** | `apm install apache/magpie --target copilot` (Copilot only) | root `plugin.json` (AP1) |
| **Kiro** | the setup snapshot (`.agents/skills/`, read natively by Kiro CLI 3.7.1 or later), or the repository as a Kiro Power (`kiro-cli powers install <fresh clone>`; in the IDE, **Import power from repository URL**) | root `plugin.json` (AP1), installed as a Power; skills at `skills/<name>/SKILL.md` |
| **OpenCode** | no marketplace: the pinned snapshot's `.agents/skills/` (project), or skills linked into `~/.agents/skills/` (personal) | native `skills/<name>/SKILL.md` |
| **Pi** | `pi install git:github.com/apache/magpie@stable` (once per user) | root `package.json` (`pi` key) + `skills/` |
| **Goose** | `goose plugin install https://github.com/apache/magpie` (once per user), then `npm ci` of the sandbox runtime | `.goose-plugin/plugin.json` + `hooks/hooks.json` |
| **JetBrains IDEs** (IntelliJ, PyCharm, …) | nothing of its own — install for the agent you run inside the IDE, e.g. Claude Code's `/plugin marketplace add apache/magpie@stable` | none; a host, not a distribution target |

Detailed steps per agent follow.

### Stable and development channels

The ref you install from decides which versions you get and when you move to a new one:

| Ref | What you get | When it moves | Who it is for |
|---|---|---|---|
| `stable` | the latest voted release, on any line | with every new highest release (`0.9.0`, `0.9.1`, `1.0.0`, …) | most people: the recommended default |
| `vX` (`v0`, `v1`) | the latest release of one major line | with every new highest release of that line | staying on `0.*` until you choose `1.*` |
| `vX-Y` (`v0-9`, `v1-0`) | the latest release of one minor line | with every release of that line | staying on `0.9.*` until you choose `0.10` or `1.0` |
| `X.Y.Z` (`0.9.0`), a tag | one exact release | never | one fixed release until you upgrade by hand |
| `main` | the development version (`.dev<YYYYMMDDHHMM>`), not voted on | with every dev-version bump | framework contributors and early testers |

The release refs move only after a release vote passes, and only ever forward, so your agent's normal update picks up each new release.
`stable`, `v0` and `v0-9` start with release `0.9.0`; until that is out, install from `main`.
Each later line's branches start with its first release.

Do not install from `vX-Y-test` or `vX-Y-stable` (`v0-9-test`, `v0-9-stable`).
The release manager prepares releases there, so they hold content that has not been voted on.
Despite its name, `v0-9-stable` is not the `stable` branch.

How each agent takes the ref (`stable` shown; any ref from the table goes in its place):

| Agent | Add or install | Refresh |
|---|---|---|
| **Claude Code** | `/plugin marketplace add apache/magpie@stable` | `/plugin marketplace update apache-magpie` |
| **Codex CLI** | `codex plugin marketplace add apache/magpie@stable` | `codex plugin marketplace upgrade apache-magpie` |
| **Copilot CLI** | `copilot plugin marketplace add apache/magpie#stable` | `copilot plugin marketplace update apache-magpie`, then `copilot plugin update <plugin>@apache-magpie` |
| **Antigravity** | `agy plugin install https://github.com/apache/magpie/tree/stable` | the same command, with the same `/tree/<ref>` |
| **Pi** | `pi install git:github.com/apache/magpie@stable` | `pi update --extensions` |
| **Goose** | takes no ref: always `main` | `goose plugin update magpie` |

For the agents not in this table, no way to pick a ref has been tested; expect `main`.
Without a ref, every agent installs `main`, the repository's default branch.

Moving between refs:

- **To a newer exact release:** remove the marketplace (or the plugin, on Antigravity and Pi), add it at the new tag, and run `/magpie-setup:setup reconcile`.
- **From `main` to a release:** the release has a lower version string (`1.0.0.dev<stamp>` to `0.9.0`), and agents do not apply that as an update.
  Remove the marketplace and add it again at the release ref.

**Snapshot installs** choose a ref too: `/magpie-setup install method:git-tag` pins a release tag,
the [git branch](../quick-start/other-install-methods.md#git-branch-development) method follows `stable`, `v0`, `v0-9` or `main`,
and `method:svn-zip` takes the signed source archive (`dist/release/magpie/<version>/`).
See [other install methods](../quick-start/other-install-methods.md).

The rules behind the refs are in the [release-branches design](../designs/2026-12-14-release-branches-and-versioned-site.md#install-refs-for-adopters).
The documentation for releases is on [`magpie.apache.org`](https://magpie.apache.org/); for `main`, in the [`main` tree](https://github.com/apache/magpie/tree/main/docs) (a `dev.magpie.apache.org` build from `main` is planned).

### Claude Code

Commands: [**Prerequisite → Claude Code**](marketplace-install.md#claude-code).

Adding the marketplace clones the repo and reads
`.claude-plugin/marketplace.json`; installing a family reads that family's
`plugin.json`. Skills then arrive under the plugin namespace, e.g.
`/magpie-release-management:vote-tally`.

**Updating** is `/plugin marketplace update apache-magpie` in a Claude Code session:
its **Update marketplace** action refreshes the listing and also updates the families you installed from it.
The terminal form, `claude plugin marketplace update`, refreshes the listing only and leaves installed plugins where they were,
so in a terminal follow it with `claude plugin update magpie-<family>@apache-magpie` for each family you installed.
That command also moves a family the session form left behind; Claude Code has no session form of it.
On a version change the `magpie-setup` plugin's bundled `SessionStart` hook
also prompts you to run `/magpie-setup:upgrade`.

The ref you add the marketplace at decides which versions the install follows:
see [Stable and development channels](#stable-and-development-channels).

With the security family, a project whose `security_model.implementation` names a plugin-backed implementation
(today `alpha-omega`, the Alpha-Omega threat-model plugin) also needs that plugin, at user scope.
Adding its marketplace is your decision; `setup` offers it and never adds it unasked
([companion page](companion-skills.md#alpha-omega-threat-model), [security-model contract](../../tools/security-model/README.md)).

### OpenAI Codex CLI

Commands: [**Prerequisite → OpenAI Codex CLI**](marketplace-install.md#openai-codex-cli).

Adding the marketplace reads `.agents/plugins/marketplace.json`.

#### Which manifest Codex reads

Not `.codex-plugin/plugin.json` by default, which is what this page used to
say. Codex resolves a manifest **per plugin root**, in this order:

1. The plugin root's own `plugin.json`, taken when it is a **regular file**
   whose `$schema` sits under `https://agent-plugins.org/schemas/`.
2. Otherwise, the first of `.codex-plugin/plugin.json`,
   `.claude-plugin/plugin.json`, `.cursor-plugin/plugin.json` that exists.

When step 1 wins, `.codex-plugin/plugin.json` is not ignored — it is merged
over the root manifest as an **overlay**, so it carries Codex-specific fields
rather than the whole manifest.

For this repo that resolves three different ways:

| Installed root | Manifest Codex actually reads |
|---|---|
| the repo root | root [`plugin.json`](../../plugin.json) — its AP1 `$schema` matches — with `.codex-plugin/plugin.json` merged over it. No catalogue installs this root as a Codex plugin |
| every family plugin (`plugins/magpie-contributor-growth/`, `-issue/`, `-mentoring/`, `-pairing/`, `-pr-management/`, `-release-management/`, `-repo-health/`, `-security/`, `-setup/`, `-utilities/`) | its own `.codex-plugin/plugin.json`, read **instead of** `.claude-plugin/plugin.json` (an overlay applies only over an AP1 root manifest), so it is a complete manifest: the same name, description and shared metadata, `skills`, and a `hooks` path — see below |
| the substrate plugins (`magpie-agent-guard`, `magpie-vetted-ops`, `magpie-adversarial-review`, `magpie-security-tools`) | `.claude-plugin/plugin.json`, reached by fallback: those roots carry neither a `plugin.json` nor a `.codex-plugin/` |

The last row is why the substrate plugins install into Codex at all despite
carrying only a Claude-Code manifest.

**Hooks.**
Codex takes a plugin's hooks from its manifest's `hooks` entry, or, with none, from `hooks/hooks.json`.
It parses each hook file strictly, as an object with only `description` and `hooks`.
Any other top-level key rejects the whole file: Codex reports a load warning and runs none of its hooks.
The `hooks/hooks.json` of each family plugin belongs to Claude Code and carries `$schema` and `modules` for the [Claude Code mods](../when-to-use-mods.md), so Codex cannot use it.
Each family plugin therefore has a `.codex-plugin/plugin.json` whose `hooks` names `./hooks/codex-hooks.json`, a file in the shape Codex parses.
Claude Code reads neither file and keeps using `hooks/hooks.json`.
For `magpie-setup` that file wires the [upgrade check](#automatic-upgrade-detection); for the other family plugins it is empty, which only stops Codex from warning about `hooks/hooks.json` on every start.
`tools/dev/check-family-plugins.py` generates these files with `--fix`, and fails any plugin in the Codex catalogue whose Codex-visible hook file carries another top-level key.

> [!WARNING]
> A plugin root's `plugin.json` must be a regular file. If it is a **symlink**,
> Codex's resolver returns no manifest at all — it does *not* fall back to
> `.codex-plugin/` or `.claude-plugin/`, and the plugin silently fails to load.
> Keep the root manifest a real file when restructuring the tree.

Verified against Codex's source rather than its prose docs, which carry no
plugins page: `find_plugin_manifest_path` in
[`codex-rs/utils/plugins/src/plugin_namespace.rs`][codex-resolve],
`DISCOVERABLE_PLUGIN_MANIFEST_PATHS` in
[`codex-rs/exec-server-protocol/src/protocol.rs`][codex-paths], and the overlay
merge in [`codex-rs/core-plugins/src/manifest.rs`][codex-overlay]. The
plugin-authoring reference now ships inside the CLI as skill assets under
[`codex-rs/skills/src/assets/samples/plugin-creator/references/`][codex-refs].

[codex-resolve]: https://github.com/openai/codex/blob/main/codex-rs/utils/plugins/src/plugin_namespace.rs
[codex-paths]: https://github.com/openai/codex/blob/main/codex-rs/exec-server-protocol/src/protocol.rs
[codex-overlay]: https://github.com/openai/codex/blob/main/codex-rs/core-plugins/src/manifest.rs
[codex-refs]: https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/plugin-creator/references

All ten family plugins are offered here, and `magpie-setup` installs by
default: a family plugin carries its skills as real directories, so Codex
installs them intact (measured — `magpie-security` gives 15 of 15). The
catalogue is checked against the live `family:` frontmatter by
`tools/dev/check-family-plugins.py`, so it cannot drift into advertising a
family that does not exist or omitting one that does.

> Codex's plugin/marketplace verbs are still evolving. If a command name
> differs, check `codex plugin --help`.

### VS Code and GitHub Copilot

Agent Plugins 1.0 support is generally available in VS Code, Copilot CLI, the
Copilot app, and the Copilot SDK on all Copilot plans. VS Code auto-detects the
plugin format from the root manifest, and Magpie's root
[`plugin.json`](../../plugin.json) declares the AP1 `$schema`, so it is loaded
as an AP1 package. Two ways in:

Commands: [**Prerequisite → VS Code / GitHub Copilot**](marketplace-install.md#vs-code--github-copilot).

Two ways in, and they read different files: installing straight from the repo
URL needs no marketplace at all, while adding `apache/magpie` as a plugin
marketplace reads the root [`marketplace.json`](../../marketplace.json).

Either way the skills become available to the agent under the plugin that ships
them. As with Codex, all ten families are offered.

> [!NOTE]
> VS Code **ignores client extension data and directories** in an AP1 package.
> Magpie's `.claude-plugin/` hook block is therefore inert here — the upgrade
> prompt is Claude Code-only (see
> [Automatic upgrade detection](#automatic-upgrade-detection)). Existing
> Copilot plugins that do not target AP1 remain supported, so the root
> `marketplace.json` keeps working regardless.

### Google Antigravity

Commands: [**Prerequisite → Google Antigravity**](marketplace-install.md#google-antigravity).

The install reads the root [`plugin.json`](../../plugin.json) and discovers
the skills under `skills/`; `agy plugin validate .` reports all of them.
Each skill becomes a slash command, and Antigravity loads `AGENTS.md`
natively, so no Antigravity-specific context file ships. Antigravity does not
install from Magpie's marketplace catalogues: its CLI cannot add the
marketplace, and its validator rejects their repository-relative sources; see
[its known limitations](../adapters/harnesses/antigravity.md#known-limitations).
Antigravity replaced
Gemini CLI, which Google retired for individual accounts on 2026-06-18;
Magpie no longer ships a Gemini extension.

No upgrade prompt fires on Antigravity yet: re-run `/magpie:upgrade`
after refreshing the plugin. The secure setup is per user; see
[the Antigravity adapter](../adapters/harnesses/antigravity.md).

### Cursor

Commands: [**Prerequisite → Cursor**](marketplace-install.md#cursor).

Cursor is one of the Agent Plugins 1.0 launch clients (and sits on the spec's
TSC), so it reads the root [`plugin.json`](../../plugin.json).

> Confirm the exact add flow in Cursor's current docs — its self-serve
> marketplace surface is evolving.

### microsoft/apm (Copilot only)

`apm` reads the root `plugin.json`, and it installs an Agent Plugins package natively only for GitHub Copilot.
Every other target refuses the package, so use that agent's own install instead.

Commands: [**Prerequisite → microsoft/apm**](marketplace-install.md#microsoftapm).

The install registers the plugin with Copilot and writes an `apm.lock.yaml` — commit it to pin the exact resolved commit.
Magpie ships no `apm.yml`: `plugin.json` owns the package's identity, and an `apm.yml` repeating those fields makes `apm` refuse the install.
A single skill cannot be installed by subpath, because the entries in the root `skills/` are symlinks.

> Registration was checked with a live install; whether the skills then load in Copilot was not.

### Kiro (AWS)

Kiro has no `marketplace add`.
It gets Magpie through one of three routes, with the steps in [the Kiro harness guide](../adapters/harnesses/kiro.md#installing-magpie):

- **Setup snapshot (recommended):** `setup` writes `.agents/skills/`, which Kiro CLI 3.7.1 or later reads natively, and the `.kiro/skills/` relay serves older CLIs and the IDE.
- **Kiro Power:** the repository root is an AP1 package.
  In the CLI, `kiro-cli powers install <fresh clone>` copies the whole repository; in the IDE, choose **Add Custom Power**, then **Import power from repository URL** with `https://github.com/apache/magpie`.
  Only the CLI install is verified (Kiro CLI 3.12.1); skill activation in a session and the IDE route are not.
- **One skill, Kiro IDE only:** import its real directory URL on a release tag, `https://github.com/apache/magpie/tree/<tag>/plugins/<family-plugin>/skills/<alias>`, not the `skills/<name>` symlink path.

### OpenCode

OpenCode has **no plugin marketplace**. Its `opencode plugin <module>` command
installs npm modules only, and Magpie is not published to npm, so there is no
marketplace install for OpenCode.

OpenCode reads native Agent Skills from these directories, walking up from the
working directory to the git worktree root for the project ones:

| Scope | Directories |
|---|---|
| Project | `.opencode/skills/`, `.claude/skills/`, `.agents/skills/` |
| Personal | `~/.config/opencode/skills/`, `~/.claude/skills/`, `~/.agents/skills/` |

So Magpie reaches OpenCode the same way it reaches the rest of the shared-path
cluster:

- **Project** — adopt the pinned snapshot; its `.agents/skills/` links are what
  OpenCode reads.
- **Personal** — link the skill directories from a framework checkout into
  `~/.agents/skills/`.

[The OpenCode adapter](../adapters/harnesses/opencode.md) covers the guard plugin.

### Pi

Commands: [**Prerequisite → Pi**](marketplace-install.md#pi).

Pi has no marketplace; it installs packages from git, npm or a local path, and
the repository root is a Pi package. Its `package.json` `pi` key names the
`skills/` tree and the Magpie extension, so one per-user install brings the
skills and the secure setup together. Pi installs the extension's runtime
dependency itself. See [the Pi adapter](../adapters/harnesses/pi.md).

### Goose

Commands: [**Prerequisite → Goose**](marketplace-install.md#goose).

Goose has no marketplace; `goose plugin install` takes a git URL and copies
the whole checkout into `~/.agents/plugins/magpie/`. Its
`.goose-plugin/plugin.json` names the family skill directories, which load as
`magpie:<skill>`, and the root `hooks/hooks.json` registers Magpie's guard
hook. Goose does not install npm dependencies, so the sandbox runtime
`agent-iso goose` runs Goose in comes from an `npm ci` of the committed
lockfile into the plugin, repeated after every `goose plugin update`.
See [the Goose adapter](../adapters/harnesses/goose.md).

### JetBrains IDEs (IntelliJ IDEA, PyCharm, GoLand, …)

A JetBrains IDE is a **host for an agent, not a distribution target of its
own** — which is why it appears in no table above and ships no manifest in this
repo. Nothing here needs installing *for* IntelliJ; you install for the agent
you run inside it.

With the **Claude Code plugin for JetBrains**, the install is the ordinary
Claude Code one, run from the IDE's Claude Code window —
[**Prerequisite → JetBrains IDEs**](marketplace-install.md#jetbrains-ides).

You do not have to run it twice. Claude Code keeps its plugin state in one
user-scope store — `~/.claude/plugins/` (`known_marketplaces.json` and
`installed_plugins.json`) — and every host that launches the same CLI reads it:
the terminal, the VS Code extension, and the JetBrains plugin alike. Install
from any one of them and the skills are there in the others. The same holds for
the [auto-install](#auto-install-arriving-magpie-ready) block: it lives in the
project's `.claude/settings.json`, so opening that project in IntelliJ reads it
exactly as opening it in a terminal does.

Project-scope installs are keyed by the project's **path**, so a repo opened at
the same path in the IDE and in a terminal shares them; a second clone
elsewhere is a separate project and installs separately.

> [!NOTE]
> This is about running *Claude Code* (or another agent with a JetBrains
> plugin) inside a JetBrains IDE. **JetBrains' own agent, Junie, is a separate
> harness** — see the [Junie guide](../adapters/harnesses/junie.md)
> ([#321](https://github.com/apache/magpie/issues/321)). It reads the
> canonical `.agents/skills/` path, so no marketplace plugin is involved.

### Not supported

- **Windsurf** — has no skills/rules marketplace; project rules are plain
  `.windsurfrules` files with no install mechanism. Skills would have to be
  converted by hand; there is no distribution channel.

## Auto-install: arriving Magpie-ready

Everything above is a person choosing what to install. A project can also
commit a recommendation, so everyone who clones it is pointed at the same
marketplace and plugins. How far that goes depends on the agent: Codex installs
its default plugin, and Claude Code records the set but leaves the install to
each contributor. The differences are structural rather than a gap someone
forgot to fill.

### What each harness supports

| Harness | Auto-install | Mechanism |
|---|---|---|
| **Claude Code** | ⚠️ recommended per family, installed by each contributor | `extraKnownMarketplaces` + `enabledPlugins` in the project's `.claude/settings.json`. Since 2.1.349 a session does not load a plugin that only the project enables until [the contributor installs it](team-adoption.md#what-a-contributor-gets-on-clone) |
| **OpenAI Codex CLI** | ✅ the floor | `policy.installation: "INSTALLED_BY_DEFAULT"` on `magpie-setup` in `.agents/plugins/marketplace.json`; every other family stays `AVAILABLE` |
| **VS Code / GitHub Copilot** | ❌ | No repo-side mechanism. The catalogue advertises; it cannot pre-install |
| **Google Antigravity** | ❌ | Install is explicit-only. Plugins are installed per user under `~/.gemini/config/plugins/`; there is no repo-side plugin declaration |
| **Pi** | ❌ by design | `pi install -l` could record the package in a project's `.pi/settings.json`, but Magpie's Pi package carries the secure setup, which is per user; install it with `pi install git:github.com/apache/magpie` instead |
| **Goose** | ❌ by design | A project's `.agents/plugins/` could carry a plugin, but Magpie's Goose plugin carries the secure setup, which is per user; install it with `goose plugin install https://github.com/apache/magpie` instead |
| **JetBrains IDEs** | Inherited | Whatever the agent running inside the IDE supports. With Claude Code's JetBrains plugin that is the row above — the project's `.claude/settings.json` applies unchanged, because plugin state is one user-scope store shared by every host of the same CLI |

Codex's `INSTALLED_BY_DEFAULT` is per-plugin, so it can express exactly the
floor this page argues for: `magpie-setup` arrives installed, every other
family stays `AVAILABLE` and opt-in. That only became possible once each family
carried its own skills — while the all-in-one existed, defaulting it on meant
defaulting *everything* on. `check-family-plugins.py` fails the build if either
value drifts.

> [!WARNING]
> Codex parses its catalogue strictly and its policy values are closed
> SCREAMING_SNAKE enums (`NOT_AVAILABLE` / `AVAILABLE` /
> `INSTALLED_BY_DEFAULT`, and `ON_INSTALL` / `ON_USE` for the optional
> `authentication`). An unknown variant does not mis-label the plugin — it
> makes `codex plugin marketplace add` reject the **whole file**, so nothing
> installs. This catalogue shipped invented values (`manual`, `none`) for a
> release before anyone ran the command.

### Claude Code: the default set

Add to the project's `.claude/settings.json` — committed, so everyone who
trusts the repo gets the same recommendation. It does not install anything:
each contributor [installs the plugins once](team-adoption.md#what-a-contributor-gets-on-clone).

```json
{
  "extraKnownMarketplaces": {
    "apache-magpie": {
      "source": { "source": "github", "repo": "apache/magpie" }
    }
  },
  "enabledPlugins": {
    "magpie-setup@apache-magpie": true,
    "magpie-utilities@apache-magpie": true,
    "magpie-agent-guard@apache-magpie": true,
    "magpie-vetted-ops@apache-magpie": true
  }
}
```

> [!TIP]
> `/magpie-setup:setup` offers to write this block for you at the end of a
> marketplace install, and `/magpie-setup:setup verify` reports it if it falls
> behind a later release's floor. Both are opt-in: the block is a convenience
> for teammates, never a prerequisite, and declining leaves a complete,
> working install.

Four plugins, for three different reasons.

`setup` and `utilities` are the framework's two **always-on families** — the
same pair the pinned-snapshot install wires unconditionally, with no way to ask
for them or opt out. Between them a newcomer gets `/magpie-setup` to adopt and
maintain the framework and `/magpie-utilities:list-skills` to discover
everything else, at the smallest always-on cost. Every other family stays
opt-in, which is the point.

`magpie-agent-guard` is not a family at all — it is a
[substrate plugin](#choosing-a-plugin-which-families), a `PreToolUse`
hook that denies shell commands which would break a hard framework rule
(pinging maintainers, a `Co-Authored-By` trailer, marking a PR ready
prematurely, leaking security language onto a public thread, emptying a PR via
force-push). It is in the default set because a guard nobody remembered to
install guards nothing: it costs no always-on context — it is a hook, not
skills — and it is most valuable in exactly the sessions where nobody was
thinking about it. Listing it here does not turn it on: like the others, it
runs only once the contributor has installed it. It only ever *denies*, so the failure mode of having it on
is a blocked command with a stated reason, not a silent action.

`magpie-vetted-ops` is the other substrate plugin, and the one entry that is
never optional: the family skills run their forge reads and writes through its
dispatcher, so without it they cannot run at all. Like the guard it adds no
always-on context. Every skill's pre-flight treats it as part of the floor even
when an older lock omits it. Installing it grants nothing: the permission rules
that let its read dispatcher run without a prompt are wired by the
[isolated setup](secure-agent-setup.md), and only where the sandbox is
configured. Without the sandbox every vetted operation keeps its prompt.

> [!NOTE]
> The guard runs from the installed plugin, so no repository or worktree needs
> a local copy — and a contributor who has not installed it is not protected by
> it. That asymmetry is the argument for putting it in the default set, and for
> naming the install commands in the project's contributing guide.

Point the marketplace at a release ref, for example `"repo": "apache/magpie@stable"`,
if the project would rather not track `main`
([which refs exist](#stable-and-development-channels)).

Contributors keep the last word: a plugin enabled this way still appears in
`/plugin`, and anyone can disable it locally.

## Upgrading Magpie

There is one command for it on every install method: the **`upgrade`** skill.
Say *"upgrade magpie"*, or invoke it by name (`/magpie-setup:upgrade` on a marketplace install, `/magpie-setup-upgrade` on a pinned snapshot; the harness table below has each agent's spelling).
A run has two phases:

1. **Move the version**, when it has to move.
   On a pinned snapshot that lags the committed `.apache-magpie.lock`, it runs [`setup update`](../../plugins/magpie-setup/skills/setup/update.md), which fetches the pinned version, refreshes the links and reconciles overrides.
   On a marketplace install with a newer version available, `setup update` runs the agent's plugin update (or prints the command where the agent has no CLI for it); the new plugins load in a new session, so you restart the agent and run `upgrade` again.
   When the new version is already installed (auto-update, `claude plugin update`, a framework `git pull`), this phase does nothing.
2. **Check and fix.**
   It checks this machine and this project against the running version: install health, project configuration, local changes and the secure agent setup.
   It shows one plan, applies only what you approve, re-checks, and prints the exact commands for anything a hard line keeps out of its reach, such as committed files.

**You are asked until you have upgraded.**
Every Magpie skill's pre-flight compares the Magpie version running now with the version this project was last installed, configured or upgraded to.
While they differ, the skill asks *"Upgrade now?"* before doing anything else, and asks again on the next skill you run until `upgrade` has run here.
Answer *not now* and the skill carries on with what you asked for.
The comparison needs the running version, which the pre-flight reads from the agent's plugin listing or from the marker the session-start hook writes; where neither is readable (the *Prompted on every skill* column below), run `upgrade` yourself after updating.
A pinned snapshot is asked on every harness: a snapshot behind the committed lock stops each skill and proposes `upgrade`.

| Agent | Invoke | How the version moves | Prompted on every skill |
|---|---|---|---|
| **Claude Code** | `/magpie-setup:upgrade` | `/plugin marketplace update apache-magpie`, or auto-update | ✅ (session hook marker) |
| **Codex CLI** | `$magpie-setup:upgrade` (Codex lists it under the plugin name on a snapshot too) | `codex plugin marketplace upgrade apache-magpie` | ✅ when `codex plugin list` is readable; the session hook prompts once ([trust it first](#automatic-upgrade-detection)) |
| **Antigravity** | `/magpie:upgrade` | re-run the install command with the same `/tree/<ref>` ([refs](#stable-and-development-channels)) | ✅ when the plugin listing is readable |
| **VS Code / Copilot, Cursor (AP1 plugin)** | `/magpie-setup:upgrade` | the editor's plugin update | ❌ run it after updating |
| **Copilot CLI** | `magpie-setup-upgrade` | the pinned snapshot: `upgrade` runs `setup update` | ✅ snapshot drift |
| **Pi** | `/skill:upgrade` | `pi update --extensions` | ❌ run it after updating |
| **Goose** | `magpie:upgrade` | `goose plugin update magpie`, then the `npm ci` from [the Goose page](../adapters/harnesses/goose.md#install) | ❌ run it after updating |
| **Grok Build** | `/magpie-setup:upgrade` | the Claude-compatible plugin update | not verified; run it after updating |
| **Cursor, Junie, OpenCode, Aider** (`.agents/skills/` from a pinned snapshot) | `magpie-setup-upgrade` (Aider: load its `SKILL.md` with `/read-only`) | `upgrade` runs `setup update` | ✅ snapshot drift |
| **Kiro** (setup snapshot, or a Kiro Power) | `setup-upgrade` for a snapshot | snapshot: `upgrade` runs `setup update`; Power in the CLI: pull or re-clone, then `kiro-cli powers install` again (no update command); Power in the IDE: **Check for updates** | snapshot: ✅ snapshot drift; Power: ❌ |

A framework checkout that links its own skills (`method: local`) upgrades with `git pull`; `upgrade` then does the check-and-fix phase.

## Automatic upgrade detection

When the marketplace updates the plugin to a new version, Magpie prompts you
to run **`/magpie-setup:upgrade`** — which checks this machine and this
project against the new version and applies the fixes you approve.
From then on every skill you run asks the same question until you have (see [Upgrading Magpie](#upgrading-magpie)).
This is **detect-and-prompt, not auto-run**:
a plugin hook cannot invoke a slash command, and Magpie never mutates an
adopter repo without the guided skill's confirmation, so the *trigger* is
automatic while the *changes* stay confirmed.

| Agent | Mechanism |
|---|---|
| **Claude Code** | `SessionStart` hook [`plugins/magpie-setup/hooks/check-upgrade.sh`](../../plugins/magpie-setup/hooks/check-upgrade.sh) compares the installed version to a marker in the plugin's persistent data dir and prompts on change. Deterministic. |
| **Codex CLI** | The same [`plugins/magpie-setup/hooks/check-upgrade.sh`](../../plugins/magpie-setup/hooks/check-upgrade.sh), on the same `startup` `SessionStart` event, wired in [`plugins/magpie-setup/hooks/codex-hooks.json`](../../plugins/magpie-setup/hooks/codex-hooks.json) as `/bin/bash -p "${PLUGIN_ROOT}/hooks/check-upgrade.sh"`. The plugin's [`.codex-plugin/plugin.json`](../../plugins/magpie-setup/.codex-plugin/plugin.json) names that file, because Codex cannot parse the Claude Code `hooks/hooks.json` (see [Which manifest Codex reads](#which-manifest-codex-reads)). `PLUGIN_ROOT` is the installed `magpie-setup` root, where the script finds its manifests and `skills/setup`. Codex sets `PLUGIN_ROOT`/`PLUGIN_DATA` (and the `CLAUDE_*` pair for compatibility), which the script reads. It runs only once you have trusted it — see the caveat below. |
| **VS Code / Copilot, Cursor (AP1)** | None. Agent Plugins 1.0 specifies no hook component and VS Code ignores client extension directories, so there is nothing to fire. Run `/magpie-setup:upgrade` after updating. |
| **Kiro** | None shipped. Magpie's manifest is Agent Plugins 1.0, which has no hook component; Kiro CLI 3.9.0 or later runs hooks only from a 1.1 manifest with `hooks.json`, which Magpie does not ship. Upgrade by the route's own step ([Kiro harness guide](../adapters/harnesses/kiro.md#upgrade-magpie)). |
| **Antigravity** | None yet. Plugins can carry a `SessionStart` hook, but Magpie does not ship one for Antigravity until a plugin-root path for it is verified. Run `/magpie:upgrade` after refreshing the plugin. |
| **Pi** | None. Run `/skill:upgrade` after `pi update --extensions`. |
| **Goose** | None. Run `magpie:upgrade` after `goose plugin update magpie` and the `npm ci` that restores the sandbox runtime. |
| Other agents | Run `/magpie-setup:upgrade` manually after updating the package. |

> [!IMPORTANT]
> **Codex hooks require a separate trust decision.** Current Codex supports plugin-local hooks, but skips non-managed definitions until the operator reviews them in `/hooks`.
> Project trust or plugin installation alone does not activate them.
> After installing `magpie-setup`, open `/hooks`, review its `SessionStart` upgrade hook (source `hooks/codex-hooks.json`), and trust it; it then runs from the next new session.
> Do the same for the guard and vetted-ops hooks, and again after any update that changes a hook definition, since Codex keys trust to the definition's hash; then verify they actually run.
> Older versions affected by [openai/codex#16430](https://github.com/openai/codex/issues/16430) still need manual upgrade checks.
> See [the native hook contract](../adapters/harnesses/codex.md#deterministic-guard-rules) and [OpenAI’s hook documentation](https://learn.chatgpt.com/docs/hooks).

The hook writes its prompt to **stdout**, which is what a `SessionStart` hook
exiting 0 has added to the session context — stderr on a zero exit reaches only
the debug log. It is read-only apart from writing its own version marker, which
goes to the client-provided persistent data directory (`CLAUDE_PLUGIN_DATA` /
`PLUGIN_DATA`), falling back to `$XDG_STATE_HOME/magpie` — never inside the
plugin checkout, which a plugin update may replace wholesale. It makes no
network calls and touches nothing in the adopter repo.

### Reconciliation when a skill first runs after an upgrade

`marketplace update`, `plugin update` and auto-update are all you need to get new skills onto your machine.
They replace the plugin files and nothing else.
They do not check whether your project's configuration and overrides still match the new skills.
Magpie does that itself, when you run a skill, so you have no extra step to remember.

Every skill runs a short self-check in its pre-flight.
It compares the skill's current configuration surface (its `surface_hash`) with the value recorded when this project was last reconciled.
That value is kept in the `reconciled:` stamp: in the committed `.apache-magpie.lock` if the project is adopted, or in `reconciled.json` in your personal layer (`<git-common-dir>/apache-magpie/`) if you have only configured it
(format in [`locks.md`](../../plugins/magpie-setup/skills/setup/locks.md#the-reconciled-block--what-was-checked-not-what-to-install)).
Nothing is fetched over the network, and a skill whose surface has not changed stays silent.

After an upgrade, the first run of a changed skill is where reconciliation happens:

- **The skill changed since the last reconciliation**, for example a new `requires_config` entry or a moved anchor that one of your overrides points at.
  The skill shows the matching ⚠ and proposes the fix, then carries on with what you asked it to do.
  The warning is shown once per change and comes back only if the skill changes again.
- **The project has never been reconciled** (it has no stamp yet).
  The skill proposes a project-wide sweep instead.
  This proposal is shown once per installed version, not once per skill.

Nothing is changed without your confirmation.
The check only detects and proposes.
Applying a fix and writing the new stamp are left to `setup`, which asks you first.

**To reconcile on demand**, without waiting for a skill to notice, run:

```text
/magpie-setup:setup reconcile
```

(`/magpie-setup reconcile` on a pinned-snapshot install.)
This checks anchors and `requires_config` for every skill the project configures or overrides, proposes each fix separately, and writes a fresh stamp.
It works with every install method.
Add `dry-run` to see the report without changing anything.
It is worth running right after a large upgrade, or before other contributors pick up the new version.
Mechanics: [`reconcile.md`](../../plugins/magpie-setup/skills/setup/reconcile.md).

**The isolated setup is checked in the same pre-flight.**
If you use the [secure agent setup](secure-agent-setup.md) on this machine, the first skill you run after an upgrade that changed its files (the sandbox wrapper and helper scripts, agent-guard, the container gateway, the dogfooded `.claude/settings.json`) proposes `/magpie-setup:isolated-setup-update`.
The same suggestion also comes back weekly by default, and the interval can be changed.
Run the skill directly at any time to check now.
Details: [Automatic reminders from the pre-flight](secure-agent-setup.md#automatic-reminders-from-the-pre-flight).

**The first skills you run show a welcome guide.**
The same pre-flight carries short first-run guides:
a [general one](../../plugins/magpie-setup/skills/setup/setup_preflight/guides/general.md) on the first Magpie skill you run —
getting started, staying current, asking in plain language, making Magpie yours —
and a family's own on the next run of a skill in that family
(today the [security family's](../../plugins/magpie-setup/skills/setup/setup_preflight/guides/security.md)).
At most one guide shows per run, and each ends with three choices.
**Continue** shows it again next time (three times at most),
**Dismiss** hides it until the next Magpie upgrade,
and **Don't show again** hides it until you ask for it back —
say *"show the security welcome again"*.
Any guide is one command away: `/magpie-setup:welcome-guide [<family>]`
(`/magpie-setup-welcome-guide` on a pinned snapshot).
The choice is kept in `reconciled.json` in your personal layer.
Mechanics: [`welcome-guide`](../../plugins/magpie-setup/skills/welcome-guide/SKILL.md).

## Versioning

The plugin version tracks the framework version in `pyproject.toml`, which is
the single authority every manifest mirrors verbatim — **including the `.devN`
suffix**. Between releases the manifests therefore read
`1.0.0.dev<YYYYMMDDHHMM>`, not `1.0.0`: a bare `1.0.0` would advertise a
release that does not exist yet. Only a tagged release carries a bare version.

**The dev suffix is a UTC timestamp, and it has to move for adopters to pick
anything up.** Anyone who installs from `main`
gets dev versions, so the suffix does reach them. `claude plugin update` compares version
strings, not commit SHAs: while the suffix stays frozen at a constant like
`.dev0`, an adopter's `claude plugin update` answers "already at the latest
version" and never moves the pinned commit, however far behind `main` the
installed copy has fallen. Their only recovery is
`claude plugin marketplace update` followed by a full uninstall + reinstall of
every plugin, which nobody discovers on their own.

The adopter's half of this is auto-update, and it is **off by default** for
`apache-magpie` because Claude Code disables it for third-party marketplaces.
A stamp that moves reaches nobody whose client never refreshes the catalogue, so
[the install guide](marketplace-install.md#claude-code) tells adopters to turn it
on, and the same page covers the equivalent for Antigravity (re-run the install), Pi
(`pi update --extensions`), Codex
(manual `marketplace upgrade`) and `apm` (lockfile by design).

**When to bump.** Not every PR — that would put every contributor in conflict
with every other over one line, for no gain on changes nobody is waiting for.
Bump when the work needs to reach installed copies: before pointing anyone at
`claude plugin update`, before announcing a change adopters should take, or
when a batch of merged work has piled up behind a stale stamp.

**How to bump.** Sync the specs first (see
[Bumping the dev version](../../CONTRIBUTING.md#bumping-the-dev-version)), then from the
Actions tab: **bump dev version** -> *Run workflow*.
[`bump-dev-version.yml`](../../.github/workflows/bump-dev-version.yml) runs the
three steps below, refreshes the framework checkout's own reconciliation stamp,
opens the result as a pull request crediting whoever pressed the button, and starts its required checks.
Review the diff, wait for the checks, then merge.
`workflow_dispatch` is restricted by GitHub to accounts with write access, so
the button is committers-only. See
[Running the dev loop](../../CONTRIBUTING.md#running-the-dev-loop) for why it is
not a draft and what each job does.

It is manual on purpose: *when* a bump is wanted is the judgement above, not
something a merge trigger can make. The same three steps still work by hand for
a release or a local experiment —
[`bump-dev-version.py`](../../tools/dev/bump-dev-version.py), then
`check-family-plugins.py --fix` and `uv lock`.

The stamp is minute-resolution and **UTC**, not local time: a repo with
contributors in several timezones needs the string to sort in the order the
bumps were actually made, and a date alone would collide whenever a day carries
more than one.

Nothing is hand-edited. `pyproject.toml` feeds the four ecosystem manifests,
and [`.claude-plugin/plugin.json`](../../.claude-plugin/plugin.json) — kept as
the metadata anchor — in turn feeds the ten per-family manifests and the marketplace entries, which
also inherit `author`, `homepage`, `repository`, and `license`. Bump
`project.version` and run `magpie-python tools/dev/check-family-plugins.py --fix`; the
same script runs as a prek hook in `--fix` mode, so a manifest left behind at
the old version is regenerated in place and the run fails until the corrected
file is staged. See
[`release-management-config.md`](../../.apache-magpie-overrides/release-management-config.md)
(`version_manifest_files`).

## Verification status

Every manifest here has been checked against the vendor's **published
documentation**; what varies is whether it has also been exercised against a
**live install**.

| Manifest | Schema source | Status |
|---|---|---|
| root `plugin.json` | [Agent Plugins 1.0.0 spec](https://github.com/agentplugins/agent-plugins-spec/blob/main/spec/1.0.0.md) + [`plugin.schema.json`](https://agent-plugins.org/schemas/1.0.0/plugin.schema.json) | Conforms to the published closed schema; enforced by `check-family-plugins.py`. Also the manifest Codex resolves first for the repo root — see [Which manifest Codex reads](#which-manifest-codex-reads) |
| `.claude-plugin/*` | Claude Code plugins reference | Verified live — `claude plugin validate . --strict` passes with 0 warnings; a family plugin installs and loads from a local marketplace replica |
| `.codex-plugin/plugin.json`, `.agents/plugins/marketplace.json` | The `codex` binary's own source and enums — native hook behavior is documented in [OpenAI’s hook reference](https://learn.chatgpt.com/docs/hooks); manifest-resolution order was checked against [`plugin_namespace.rs`][codex-resolve] and [`protocol.rs`][codex-paths] | **Verified live** — `codex plugin marketplace add` + `plugin list` against codex 0.154.0. The first live run is what caught the invented `policy` values the documentation check could not; the enums are now enforced by `check-family-plugins.py`. Note the root `.codex-plugin/plugin.json` is an **overlay** on the root manifest, not the manifest itself, while a family plugin's `.codex-plugin/plugin.json` is the whole manifest. The `magpie-setup` upgrade hook was checked live with the app server's `hooks/list` against codex 0.154.0: it loads from `hooks/codex-hooks.json` with no warning, untrusted until reviewed, where the Claude Code `hooks/hooks.json` failed with ``unknown field `$schema` ``. See the hook-trust note above |
| root `marketplace.json` | Copilot / VS Code plugin marketplace docs | Legacy-format catalog, explicitly still supported alongside AP1. Not yet live-installed |

The skills themselves are checked against the
[Agent Skills specification](https://agentskills.io/specification), which AP1
defers to. Worth stating explicitly, because it looks like a problem and is
not: 45 of the 74 `description` fields contain the framework's
`<placeholder>` syntax (`<tracker>`, `<upstream>`, …). The spec constrains
`description` on **length only** — 1–1024 characters, non-empty — and places no
restriction on angle brackets; the character-class rules apply to `name`, which
every skill satisfies. So the placeholders are conformant, not a portability
risk to design around.

Re-check each against the vendor's current documentation before a marketplace
publish. Manifests that fail live validation should be fixed here and
re-released — none of them change how the ASF source release is built or
signed.
