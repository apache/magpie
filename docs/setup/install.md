<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Install & first runs](#install--first-runs)
  - [The first run](#the-first-run)
  - [Before the first run](#before-the-first-run)
  - [Try these first](#try-these-first)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Install & first runs

Install just this family — one plugin, 12 skills. Sandbox, clean environment, and the framework's own install/upgrade.

Once you have [added the marketplace](../setup/marketplace-install.md):

```text
/plugin install magpie-setup@apache-magpie
```

New to Magpie? The [quick start](../quick-start.md) walks the whole path in
one place — install, the first `/magpie-setup:setup` run, and a recording of it
happening — plus the other agents and the secure-isolation setup to run next.

The `setup` skill (`/magpie-setup:setup`) opens with a one-minute
[welcome guide](../../plugins/magpie-setup/skills/setup/setup_preflight/guides/setup.md):
the typical flow, what needs configuring, what to ask it, and how to make it yours.
If no Magpie skill has run here before, the general Magpie welcome comes first and this one on the next `setup` run.
The other setup-family skills do not show it.
Dismiss it, or hide it for good, from its last line;
*"show the setup welcome again"* or `/magpie-setup:welcome-guide setup` brings it back.

## The first run

This family is what the other nine defer to. `/magpie-setup:setup` (`/magpie-setup`
on a [pinned-snapshot install](marketplace.md#skill-names-differ-by-install-method)) works out how
Magpie should be wired into the checkout in front of it, prints the plan, and
waits — the same run the quick start opens with:

![A `/magpie-setup:setup` run in Claude Code: the picker with the baseline three already ticked, the plugins installed for the user, then the secure-agent setup proposing its changes and waiting for approval before writing anything](../../assets/quickstart/magpie-setup.svg)

Nothing is written before you approve it.

## Before the first run

<!-- BEGIN generated: skill-config (tools/dev/check-skill-config.py --fix) -->

**Nothing here has to be configured.** These skills read the file below
when it exists — yours in your personal layer or the project's in
`.apache-magpie-overrides/` — and fall back to a documented default when
it does not.

**Optional.** Each has a documented fallback; absent, the skill still runs.

| File | What it carries | Read by |
|---|---|---|
| [`magpie-setup.md`](../../plugins/magpie-setup/templates/magpie-setup.md) | Overrides for the setup family's own checks. Every key has a default. | `setup` |
| [`privacy-llm.md`](../../plugins/magpie-setup/templates/privacy-llm.md) | Which model tier may see which class of content, for projects routing foundation-private information away from third-party models. | `privacy-llm` |
| [`project.md`](../../plugins/magpie-setup/templates/project.md) | Project manifest. Identity, repositories, mailing lists, tools enabled, CVE tooling, GitHub project-board + issue-template field declarations. The single file every skill reads to resolve project-scoped references. | `isolated-setup-install`, `setup` |
| [`skill-sources.md`](../../plugins/magpie-setup/templates/skill-sources.md) | The install gate for pulling skills/families from trusted external repos. Lists the source ids this project trusts and commits each pin. `/magpie-setup:setup` fetches only what is listed here. Leave empty to run only in-tree framework skills. See [`docs/skill-sources/`](../skill-sources/README.md). | `setup` |

<!-- END generated: skill-config -->

## Try these first

*Illustrative shapes, not real transcripts — your output will differ. Nothing
below sends, merges, or posts anything without you confirming it.*

**Wire Magpie into this checkout.**

```text
/magpie-setup:setup
```

![A `/magpie-setup:setup` run, the same run as The first run above: the family picker, the plugins installed for the user, then the secure-agent setup proposing its changes and waiting for approval before writing anything](../../assets/quickstart/magpie-setup.svg)

**Bring back the setup tour.**

```text
/magpie-setup:welcome-guide setup
```

![A welcome-guide run for the setup family: the guide printed as is, with the typical flow from checking status to adopting for the team and the choices to continue, dismiss or hide it, and nothing changed](../../assets/quickstart/families/setup/welcome-guide.svg)

**See what is wired up.**

```text
/magpie-setup:status
```

![A status run: the adoption mode, the project's committed floor and its marketplace, the snapshot and drift lines, and a pointer to setup verify for what this machine has installed](../../assets/quickstart/families/setup/status.svg)

**Put the agent in its sandbox.**

```text
/magpie-setup:isolated-setup-install
```

![An isolated-setup-install run listing three proposed changes — settings.json, settings.local.json and the user scripts directory — showing the shell rc line for you to add yourself, and waiting for confirmation](../../assets/quickstart/families/setup/isolated-setup-install.svg)

**Check it landed.**

```text
/magpie-setup:isolated-setup-verify
```

![An isolated-setup-verify run: green checks for the settings, pinned tools, denials, project root, gh and uv state, and one warning that no container gateway is wired](../../assets/quickstart/families/setup/isolated-setup-verify.svg)

**Find out what the sandbox blocks.**

```text
/magpie-setup:isolated-setup-doctor
```

![An isolated-setup-doctor run: nine probes, one failing on a localhost loopback refused by the egress proxy, one not applicable with no container runtime installed, the matching troubleshooting entry named, and nothing edited](../../assets/quickstart/families/setup/isolated-setup-doctor.svg)

**Decide which models may read private mail.**

```text
/magpie-setup:privacy-llm
```

![A privacy-llm first run: the detected stack of the agent alone, the agent-only variant proposed and confirmed, the file written to the personal layer, then the approved-model gate and the PII redactor proved end to end](../../assets/quickstart/families/setup/privacy-llm.svg)

**Upgrade in one run.**

```text
/magpie-setup:upgrade
```

![An upgrade run printing one plan: fix, update, add and check items, a loud line counting the one item that leaves the sandbox, the command left for you to run, and one approval prompt before anything changes](../../assets/quickstart/families/setup/upgrade.svg)

**See where your sandbox setup drifted.**

```text
/magpie-setup:isolated-setup-update
```

![An isolated-setup-update run: the framework checkout behind main, a drifted user-scope script copy and two missing read-only allow entries, each with its follow-up, the denials re-checked, and nothing pulled, copied or merged](../../assets/quickstart/families/setup/isolated-setup-update.svg)

**Sync your config to your other machines.**

```text
/magpie-setup:shared-config-sync
```

![A shared-config-sync run in the sandbox: the private remote confirmed, two modified files, a drafted commit message approved, then the commit and the pull-and-push commands handed to you to run, never a force-push](../../assets/quickstart/families/setup/shared-config-sync.svg)

**Send an override back upstream.**

```text
/magpie-setup:override-upstream
```

![An override-upstream run: the chosen override and the framework step it modifies, judged upstreamable as an opt-in config knob, the plan for the framework clone, and every git step waiting for a yes](../../assets/quickstart/families/setup/override-upstream.svg)

**Fix a Magpie bug you hit.**

```text
/magpie-setup:upstream-fix
```

![An upstream-fix run: three quirks from the session classified and searched for prior art, one new framework bug proposed as its own PR, one already fixed in an open PR, one a local misconfiguration, and nothing opened without a yes](../../assets/quickstart/families/setup/upstream-fix.svg)
