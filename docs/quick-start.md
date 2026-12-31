<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Quick start](#quick-start)
  - [Installation or Adoption?](#installation-or-adoption)
  - [Security for your setup](#security-for-your-setup)
  - [The walkthrough](#the-walkthrough)
    - [Step 1 — install from the Apache Magpie Marketplace](#step-1--install-from-the-apache-magpie-marketplace)
    - [Step 2 — run `/magpie-setup:setup`](#step-2--run-magpie-setupsetup)
    - [Step 3 — isolate & guard](#step-3--isolate--guard)
    - [Step 4 — set up privacy](#step-4--set-up-privacy)
    - [Step 5 — use it](#step-5--use-it)
    - [Step 6 — consider adopting Magpie](#step-6--consider-adopting-magpie)
  - [What each family solves](#what-each-family-solves)
  - [Other installation methods](#other-installation-methods)
  - [Cross-references](#cross-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Quick start

![The baseline four plugins, the tools plugin and one family installed, then a triage run: 38 open PRs, 12 untriaged, with a proposed action for each and a confirmation prompt](../assets/quickstart/install.svg)

*Illustrative. The whole of it: install, run a skill, get an answer you confirm.*

Install Apache Magpie into the agent you already use, in a couple of
commands: one to add the **Apache Magpie Marketplace**, one per family you
want. Nothing is
committed to your repository, and nothing is changed in it.

**This install is yours, on this machine.** It needs no decision from your
project and no opt-in from your teammates. Committing anything for other
people is a separate act called **adoption** —
[Installation or Adoption?](quick-start/two-ways.md) draws the line.

**What you get.** 91 skills your agent can run, grouped into 10 **families** —
PR triage and review, issue triage, security-report handling, release
management, contributor mentoring. Install only the families you need; each one
you add costs context in every session —
[what each family solves](quick-start/families.md) lists all ten, after the
install steps.

---

## Installation or Adoption?

**Installing** puts the marketplace and the plugins into your agent and writes
nothing to any repository. That is what the steps below do, and it is all most
people ever need. **Adoption** is the separate, later act of a repo's
maintainers committing a floor that everyone who clones it picks up.

The two differ in one thing only — whether anything is committed for other
people — and you do not have to choose before installing.

**Preparing the repository for agentic contributions** is a third, separate
step, and it is the maintainers' too. The
[`prepare-for-agents`](../plugins/magpie-utilities/skills/prepare-for-agents/SKILL.md) skill walks
through it: a root `AGENTS.md` with every agent's instruction file pointing at
it, the project's own skills, the harness settings and hooks, and the
contributor docs (AI-contribution policy, PR disclosure, commit attribution).
It works whether or not the repo has adopted Magpie (it proposes adoption as
one of its steps), every change is a proposal you confirm, and running it again
later re-checks and improves what an earlier run prepared. What it improves
helps every contributor's agent, whether or not they use Magpie.

[**Installation or Adoption?**](quick-start/two-ways.md) compares all three side by side.

---

## Security for your setup

**Read this before you point a skill at anything real.**
A maintainer's agent reads text written by strangers (issues, pull requests, mailing lists, pre-disclosure security reports)
while the same session holds your SSH keys, your push rights, your tokens and your mail.
Text it reads can try to give it orders, and a confused or hijacked agent acts in your name:
a public comment that pings maintainers, a push you did not mean, an embargoed report pasted somewhere public.

Magpie makes isolation part of the default setup, not a later hardening pass:

- **The agent cannot reach what it should not.** A clean environment strips your tokens, and an OS sandbox keeps commands away from `~/.ssh`, your other projects and any network host you did not allow.
- **Nothing public happens without you.** The action guard blocks known-bad commands, and every skill drafts a comment, review or mail and waits for your yes.
- **Pick sandbox auto-allow (`[sandbox-auto]`) day to day.** Commands inside the sandbox run unasked; anything leaving it still asks.
- **Never skip permissions.** `--dangerously-skip-permissions`, `--yolo` and their kin wave through everything your rules do not name; Magpie prints a `PERMISSIONS SKIPPED` warning on every prompt while they are on.

The cost is a one-time setup ([Step 3](#step-3--isolate--guard)) and the odd allowlist entry.
**[Security for your setup](quick-start/security.md)** is the full chapter: what each layer stops and does not stop, the pros and cons, the permission modes, and how to read your posture.
To learn how it all works, with exercises, take [the lesson](education/security-for-your-setup.md).

---

## The walkthrough

Six steps, in order. One and two are the install. Three and four are the
safety layers, and **both are strongly recommended** — Magpie's skills read
issues, pre-disclosure security reports and private mailing lists, so neither
is a nice-to-have. Five and six are what you do with it.

### Step 1 — install from the Apache Magpie Marketplace

Installing is a **one-time, per-machine** step for whichever agent you use. It
writes nothing to any repository and your teammates are unaffected.

![Adding the apache-magpie marketplace, then installing the baseline — magpie-setup, magpie-vetted-ops, magpie-agent-guard, magpie-utilities — then magpie-security-tools and one family, with nothing written to the repository](../assets/quickstart/step-install.svg)

→ [**Prerequisite: install Magpie from your agent's
marketplace**](setup/marketplace-install.md) has the commands, one section per
agent: Claude Code, OpenAI Codex CLI, VS Code / GitHub Copilot, Google
Antigravity, Cursor, `microsoft/apm`, Pi, Goose, and JetBrains IDEs.

**Take the baseline — four plugins, strongly recommended on every machine:**

- **`magpie-setup`** — install this one first; nothing else installs, upgrades,
  configures or adopts without it, and it carries the secure-isolation skills
  from [Step 3](#step-3--isolate--guard).
- **`magpie-vetted-ops`** — always installed: the dispatcher the family skills
  run their GitHub reads and writes through. It adds no always-on context.
- **`magpie-agent-guard`** — the deterministic pre-execution guard, a hook that
  inspects each shell command before it runs and denies the dangerous shapes.
- **`magpie-utilities`** — `list-skills` and the small tools you reach for when
  you want to know what is actually installed.

Those four are exactly the **floor** a project commits when it adopts Magpie,
so taking them is taking what a project would recommend to every contributor.

Then add **one plugin per family you actually want**, against a problem you
have today; you can install more at any time.
Add `magpie-security-tools` with the first family: it carries the framework tools the family skills run, and every family that runs one needs it, whatever its name says. Pick them from
[What each family solves](quick-start/families.md) — the ten families, with the
problem each one solves.

Each family has an **Install & first runs** page — the one
command for that family and a few things to try once it is in:
[setup](setup/install.md) ·
[security](security/install.md) ·
[release-management](release-management/install.md) ·
[pr-management](pr-management/install.md) ·
[issue](issue-management/install.md) ·
[repo-health](repo-health/install.md) ·
[contributor-growth](contributor-growth/install.md) ·
[utilities](utilities/install.md) ·
[mentoring](mentoring/install.md) ·
[pairing](pairing/install.md)

**Check what landed** with `/plugin` → *Installed*, filtered to `magpie`:

![The Claude Code /plugin Installed tab filtered to magpie: the baseline four, magpie-security-tools and one family from the apache-magpie marketplace, each marked enabled, with how many times its skills have been used](../assets/quickstart/installed-plugins.svg)

Every row names the marketplace it came from, whether it is enabled, and how
many of its skills you have actually used — which is the honest way to decide
whether a family is earning its always-on context.

> [!IMPORTANT]
> **There is no install-everything plugin, by design.** Every installed skill
> advertises itself to the model on every turn, used or not — all the families
> at once would cost many times the always-on tokens of the one family you
> picked on purpose. See
> [Choosing a plugin](setup/marketplace.md#choosing-a-plugin-which-families).

> [!NOTE]
> **Per-family works on every agent listed.** A family plugin carries its
> skills as real directories, so nothing depends on a client following a
> symlink — measured on Codex, not assumed.

> [!TIP]
> **Installed a family and want to use it now?**
> [Your first run with a family](quick-start/first-run.md) walks the whole
> thing in terminal steps — the pre-flight stopping, the setup wizard, the
> configuration it scaffolds, and the same command working on the retry.

---

### Step 2 — run `/magpie-setup:setup`

The marketplace install above is complete on its own: the skills are in your
agent and you can start using them. `/magpie-setup:setup` is what you run next when
you want Magpie wired into a **project** rather than only into your own agent —
a committed floor, project config, or overrides. Committing those for everyone
who clones the repo is **adoption** —
[`setup/team-adoption.md`](setup/team-adoption.md).
This page uses the marketplace names (`/<plugin>:<skill>`); on a pinned-snapshot install
the same skills answer to shorter names such as `/magpie-setup` — see
[Skill names differ by install method](setup/marketplace.md#skill-names-differ-by-install-method).

One command. It works out which method fits this checkout, prints the plan it
intends to carry out, and waits:

```text
/magpie-setup:setup
```

**Or just ask for it.** Magpie's skills are model-invoked, so the slash form is
a shortcut, never the only way in — every step on this page has a plain-language
equivalent that works on every harness, including the ones with no slash
commands at all:

> set Magpie up for this project

Both reach the same skill. Use whichever you prefer; this page shows the slash
form first because it is unambiguous, and the sentence beside it because that
is what most people actually type.

![A `/magpie-setup:setup` run in Claude Code: the picker with the baseline four and the tools plugin already ticked, the plugins installed for the user, then the secure-agent setup proposing its changes and waiting for approval before writing anything](../assets/quickstart/magpie-setup.svg)

Nothing is written before you approve it. Afterwards, `/magpie-setup:setup verify`
(*check that Magpie is set up correctly here*) re-runs the health check and
drift detection, and `/magpie-setup:status` (*what Magpie do I have
installed?*) prints what is currently installed.

Not sure you need this step? [Installation or Adoption?](quick-start/two-ways.md)
draws the line.

**Every skill configures itself on first use.** You do not have to remember
which projects are set up, or run anything to prepare a family before you use
it: 79 of the 91 skills open with a silent pre-flight — the twelve exceptions are
the setup skills themselves, which are what you run to fix whatever it finds.

The first time you call a skill in a project, that pre-flight works out how
Magpie is installed here and whether this project is adopted. If anything is
unresolved it **stops and proposes `/magpie-setup:setup`** rather than guessing:

- a pinned-snapshot project whose snapshot was never fetched on this machine,
  or that is on a different framework version than the project pins;
- a marketplace install in a project with no `<project-config>/` directory,
  where every `<placeholder>` in the skill is unresolved.

The alternative to stopping is a skill that runs against the wrong tracker, so
it stops. Once the project is set up the check costs three file checks and
prints nothing, on every invocation thereafter.

Each family's README opens with a recording of exactly this — its own first
run, pre-flight and all. [What each family solves](quick-start/families.md)
links to all ten.

---

### Step 3 — isolate & guard

**Strongly recommended, and part of the default setup rather than a later
hardening pass.** Magpie's skills read issues, pre-disclosure security reports
and private mailing lists, so this belongs in place before you point a skill at
anything real.

> **Why it matters for a maintainer:** see [Security for your setup](#security-for-your-setup) above,
> and the [full chapter](quick-start/security.md).

One run installs two different protections: a **sandbox**, which confines what
a command can reach, and the **action guard**, which decides whether a command
runs at all. A sandbox will not stop a legal `gh pr comment` from pinging four
maintainers who did not ask; a guard will not stop a command from reading
`~/.ssh`.

In a repository that has adopted Magpie, each session opens with a warning
until this is in place: trying Magpie out is fine without it, but do not point
a skill at pull requests, issues or mail from people you do not know.
It also turns on the prompt-free read path of `magpie-vetted-ops`, which is
installed everywhere but bypasses no prompt without the sandbox.

| Harness | What to run |
|---|---|
| **Claude Code** | `/magpie-setup:isolated-setup-install` — the guided install below. |
| **OpenAI Codex CLI** | [Codex setup lifecycle](adapters/harnesses/codex.md#setup-isolated-lifecycle). |
| **Google Antigravity** | [Antigravity setup lifecycle](adapters/harnesses/antigravity.md#setup-isolated-lifecycle) — user-scope, never per repository. |
| **Pi** | [Pi setup lifecycle](adapters/harnesses/pi.md#setup-isolated-lifecycle) — one per-user `pi install`, never per repository. |
| **Goose** | [Goose setup lifecycle](adapters/harnesses/goose.md#setup-isolated-lifecycle) — one per-user plugin install, then `agent-iso goose`. |
| **Anything else** | The [secure setup guide](setup/secure-agent-setup.md) and your runtime's adapter. |

```text
/magpie-setup:isolated-setup-install
```

> isolate my agent with Magpie's secure setup

![The secure-agent setup: three proposed changes, a confirmation, then the sandbox, the clean environment and the status line in place](../assets/quickstart/step-isolation.svg)

It surfaces every sudo, shell-rc and settings-file change for approval before
applying it. When it finishes you have a filesystem and network sandbox, a
clean environment with your credentials stripped, the status line below, and
the guard wired in front of every shell command.

**The footer tells you which posture you are in, on every render:**

![A session where /sandbox reports "Sandbox enabled with auto-allow for bash commands": the terminal footer opens with a yellow `[sandbox-auto]` tag, followed by the project, the branch and the model](../assets/session-sandboxed.png)

| Tag | Means |
|---|---|
| `!!! PERMISSIONS SKIPPED !!!` white on red | permissions bypassed: stop, and restart without the flag |
| `[sandbox]` green | sandboxed, still prompting per command |
| `[sandbox-auto]` yellow | sandboxed, not prompting — auto-allow |
| `[NO SANDBOX]` bold red | not sandboxed |

![A session after /sandbox reports "Sandbox disabled": the footer opens with a bold-red `[NO SANDBOX]` tag ahead of the project, branch and model](../assets/session-no-sandbox.png)

After the tag comes the project, branch, model, and the branch's PR once it has
one — so several sessions across worktrees stay apart.

#### Pros and cons, in short

The cost is a one-time setup, and the odd allowlist entry when a legitimate step (an SSH push, a socket, a path outside the project) is blocked.
Running without it puts every credential and every file on the machine within the agent's reach.
[Security for your setup](quick-start/security.md#the-layers-and-what-each-one-stops) has the full table: what each layer stops, and what it does not.

#### Choosing how much it asks

The sandbox decides what a command *can* reach; the permission mode decides whether you are *asked* first.
**Sandbox with auto-allow (`[sandbox-auto]`) is the recommended day-to-day mode.**
Commands inside the sandbox run unasked and anything leaving it still asks; `deny` rules, specific `ask` rules and the guard still apply.
Plain `[sandbox]` asks for everything, and Claude Code's auto mode belongs only on top of the sandbox.
The full comparison is in [Choosing how much it asks](quick-start/security.md#choosing-how-much-it-asks).

**Never skip permissions.**
`--dangerously-skip-permissions`, Codex's `--dangerously-bypass-approvals-and-sandbox`, Copilot's `--yolo` and a per-call `dangerouslyDisableSandbox` wave through everything your rules do not name, and some drop the sandbox too.
Magpie reads text from strangers, so one prompt injection is then enough to act in your name.
Set `"permissions": { "disableBypassPermissionsMode": "disable" }` in `~/.claude/settings.json`,
and fix a blocked step with an allowlist entry or a [vetted operation](../tools/vetted-ops/README.md), never a bypass.
While permissions are skipped, Magpie prints a `PERMISSIONS SKIPPED` message at session start and on every prompt, and the footer leads with it
([what each switch removes](quick-start/security.md#never-skip-permissions)).

Confirm the install with `/magpie-setup:isolated-setup-verify` — *check my
agent isolation* — which reports ✓/✗/⚠ for every piece.

→ **The dedicated page:** [Security for your setup](quick-start/security.md) ·
**how it all works, with exercises:** [the lesson](education/security-for-your-setup.md) ·
**why each layer exists, and what it does not stop:**
[`setup/secure-agent-internals.md`](setup/secure-agent-internals.md) ·
**full install walkthrough:** [`setup/secure-agent-setup.md`](setup/secure-agent-setup.md) ·
**what the guard denies and why it is a hook rather than a rule:**
[`tools/agent-guard/README.md`](../tools/agent-guard/README.md) ·
**harness coverage:** [adapters matrix](adapters/README.md) — Codex and Cursor
have no action guard today.

---

### Step 4 — set up privacy

**Strongly recommended, and the one step about your project's data rather than
your machine.** Step 3 constrains what the agent can reach and what it may run.
Neither half has an opinion about the thing Magpie is actually for: reading a
PMC's private list, or a security report still under embargo, and sending it to
a model. That is a command that *should* run, doing exactly what it was asked —
and exporting somebody else's confidential text while it does.

```text
/magpie-setup:privacy-llm
```

> set up privacy for this project

![A privacy-llm run: the LLM stack detected, the matching variant written to the gitignored local directory, the PII redactor proven end to end, and the approved-LLM gate refusing an unregistered local model](../assets/quickstart/step-privacy.svg)

Two mechanisms, separate because they protect different people:

- **the approved-LLM gate** protects the *project* — a skill refuses to fetch
  private-list mail unless every model in the active stack is approved;
- **PII redaction** protects the *third parties a reporter names*, swapping
  them for hash-prefixed identifiers before any model sees the text.

The skill detects your stack rather than interviewing you, writes the matching
variant to your personal layer (`<git-common-dir>/apache-magpie/`, or
`.apache-magpie-local/` in an adopted repo), then **proves it** by running
both. A gate that says no is the useful output: it names the unapproved model
and leaves your configuration alone until you decide.

Re-run it after `/magpie-setup:setup update` — what counts as approved can narrow
between versions.

→ **The recipes, the variants, and what each mechanism does:**
[`setup/privacy-llm.md`](setup/privacy-llm.md). The approved registry is
**provisional**, pending a ratified ASF Legal policy for AI-assisted handling
of foundation private data; that page carries the full caveat.

---

### Step 5 — use it

![Listing the installed skills, then a triage pass returning 38 open PRs with a proposed action for each and nothing posted](../assets/quickstart/step-use.svg)

Ask in plain language:

> review PR #5193

> triage the latest security reports

or call a skill by name. A marketplace install namespaces skills under the
**plugin** that provides them, as `/<plugin>:<skill>`:

```text
/magpie-pr-management:pr-triage
/magpie-security:issue-triage
```

`/magpie-utilities:list-skills` — *what Magpie skills do I have?* — prints
everything that is installed.

---

### Step 6 — consider adopting Magpie

![An adopt run: three paths staged and not committed, what a contributor gets on clone, and what it does not restrict](../assets/quickstart/step-adopt.svg)

Everything so far was yours alone: the plugins live in your agent, and your
repository has not changed. **Adoption is the separate act of deciding this for
the project** — and it belongs to the repo's maintainers, together, not to
whoever installed first.

Adopting commits a **floor**: an `.apache-magpie.lock` recording what the
project recommends, and a default plugin set in the repo's
`.claude/settings.json` derived from it. A contributor who clones the repo and
trusts it gets the marketplace and the recommended plugins named for them, and
[installs them once](setup/team-adoption.md#what-a-contributor-gets-on-clone). It is a floor, never a ceiling: nobody is stopped
from installing more or running a newer Magpie, and a maintainer can reverse
the whole thing in a PR.

Worth doing once the project — not one maintainer — agrees on what it wants to
recommend. It obliges nobody: a contributor who would rather not use Magpie at
all is unaffected.

The command is `/magpie-setup:setup adopt`, or ask for it — *adopt Magpie for this
repository so everyone gets the same recommendation*. Nothing runs it for you: unlike
configuration, adoption is never automatic.

→ [**Team adoption**](setup/team-adoption.md) is the full walkthrough: what
gets committed, how the floor is chosen, and what a contributor sees on clone.
Still deciding? [**Installation or Adoption?**](quick-start/two-ways.md)
compares the two side by side.

---

## What each family solves

Skills ship in ten **families**, and you are not meant to take all of them.
[**What each family solves**](quick-start/families.md) lists every one with the
problem it solves and what it offers, so you can pick against a problem you
have today.

---

## Other installation methods

The marketplace is not the only route. A project can install the framework as a
**pinned snapshot** committed to the repo — the answer when an agent has no
marketplace at all, when you need the signed ASF source release, or when every
contributor and CI job should sit on one committed version. A clone of the
framework itself takes a third route and **self-adopts**.

→ [**Other installation methods**](quick-start/other-install-methods.md) covers
all three, with the copy-pasteable bootstrap for each. They are complementary, not exclusive:
pin the snapshot for the project and keep the marketplace plugin for yourself
if you prefer.

---

## Cross-references

- [`docs/index.md`](index.md) — what Magpie is and which skill families exist.
- [**The Apache Magpie Marketplace**](setup/marketplace.md) — the full
  reference: every agent that can add it, per-family plugins, versioning.
- [`docs/prerequisites.md`](quick-start/prerequisites.md) — what individual skills need
  (GitHub auth, Gmail MCP, browser).
- [`docs/setup/README.md`](setup/README.md) — the setup skill family.
