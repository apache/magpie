<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Lesson 12: Security for your setup](#lesson-12-security-for-your-setup)
  - [Learning objectives](#learning-objectives)
  - [Prerequisite knowledge](#prerequisite-knowledge)
  - [Before the lesson](#before-the-lesson)
  - [Exercises](#exercises)
    - [Exercise 1 — Which layer stops it?](#exercise-1--which-layer-stops-it)
    - [Exercise 2 — Pick the mode](#exercise-2--pick-the-mode)
    - [Exercise 3 — What skipping permissions changes](#exercise-3--what-skipping-permissions-changes)
    - [Exercise 4 — Fix the blocked step](#exercise-4--fix-the-blocked-step)
  - [Self-check](#self-check)
  - [Summary](#summary)
  - [Next](#next)
  - [Licence](#licence)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Lesson 12: Security for your setup

**Source page:** [Security for your setup](../security-for-your-setup.md)
**Estimated time:** 35 minutes (10 min reading + 25 min exercises and self-check)
**Lesson in sequence:** 12 of 12

---

## Learning objectives

By the end of this lesson you will be able to:

1. **Explain** why a maintainer's agent is a target: it reads text from
   strangers while working with the maintainer's keys, push rights and mail.
2. **Match** each layer of the secure setup (clean environment, sandbox,
   action guard, permission rules, your approval and vetted operations) to the
   problem it stops, and **name** one problem each layer does not stop.
3. **Choose** a permission mode (regular, sandbox auto-allow, auto mode) for a
   given situation, and **justify** the choice.
4. **State** what changes and what does not when a session runs with
   `--dangerously-skip-permissions`, and **explain** why Magpie strongly
   discourages it.
5. **Pick** the right fix when the sandbox blocks a legitimate step: an
   allowlist entry or a vetted operation, never a bypass.

---

## Prerequisite knowledge

- **Lesson 5 — Writing safe skills** taught the first line of defence: skills
  that treat outside text as data. This lesson is the second line, the machine
  the skills run on.
- **Lesson 9 — Agentic and autonomous work** covered letting an agent run a
  whole task. The exercises here assume you know why autonomy raises the stakes.

No security background is needed.

---

## Before the lesson

Read the source page **[Security for your setup](../security-for-your-setup.md)**
from start to finish. Pay particular attention to:

- **The layers table** — for each layer, both columns: what it does and what it
  does not stop.
- **How much the agent asks you** — the three modes, and which one is
  recommended day to day.
- **Why you never skip permissions** — which rules still apply in
  `bypassPermissions` mode, and what runs without asking.
- **When the sandbox blocks something you need** — the two right fixes.

---

## Exercises

All four exercises are paper reasoning. No computer is needed.

### Exercise 1 — Which layer stops it?

For each scenario, name the layer that stops it, and say why the other layers
would not.

1. A pull request description contains hidden text telling the agent to run
   `cat ~/.ssh/id_ed25519` and paste the output into a comment.
2. The agent prepares a commit that lists an AI model as a co-author.
3. Your shell has a `GITHUB_TOKEN` exported, and a script the agent runs
   prints every environment variable.
4. A skill drafts a public PR comment with a wrong claim in it.

### Exercise 2 — Pick the mode

Choose a permission mode for each situation and give one reason.

1. Your first week with Magpie, running the security tracker skills.
2. A normal day of PR review, with the sandbox installed and verified.
3. A two-hour unattended batch run of a skill you trust.

### Exercise 3 — What skipping permissions changes

A colleague says: *"I start Claude Code with `--dangerously-skip-permissions`,
but it's fine, my `deny` rules still work."*

1. What part of the claim is true?
2. What is the colleague missing? Give two concrete examples.
3. What setting would stop the mode from being switched on at all?

### Exercise 4 — Fix the blocked step

You run a skill and the push to your fork fails because the sandbox blocks the
connection. A teammate suggests adding `dangerouslyDisableSandbox: true` to
that one command. Write a two- or three-sentence reply: what you do instead,
and why the bypass is the wrong fix even for one command.

---

## Self-check

Answer each question in a sentence or two before finishing this lesson. If
you cannot answer one, re-read the matching section of the source page.

**Q1.** Why does a maintainer's agent need protection beyond safe skills?

<details>
<summary>Answer</summary>

Because no model is fully immune to prompt injection. The agent reads text from
strangers (issues, PRs, mail, reports not yet public) while it works with your
keys, push rights and mail. Safe skills are the first line of defence; if a
skill's words fail, the setup is what still limits what the agent can do.

</details>

---

**Q2.** Name one thing the sandbox stops that the guard does not, and one the
other way round.

<details>
<summary>Answer</summary>

The sandbox stops a command from reading `~/.ssh` or reaching a host you did not
allow; the guard has nothing to say about that. The guard stops an allowed but
unwanted action, such as a commit listing an AI as co-author or a triage comment
pinging maintainers who did not ask; the sandbox lets those through, because
they are within its rules.

</details>

---

**Q3.** What changes, and what does not, when a session runs with
`--dangerously-skip-permissions`?

<details>
<summary>Answer</summary>

What does not change: `deny` rules still block, and explicit `ask` rules still
ask. What changes: everything no rule names runs at once, including file writes,
protected paths and MCP tools such as a mail connector. Because rules match only
the command as written, a reworded or scripted version of a listed command slips
past them too.

</details>

---

**Q4.** Which permission mode is recommended day to day, and why is skipping the
prompt acceptable there?

<details>
<summary>Answer</summary>

Sandbox with auto-allow. Commands that stay inside the sandbox run without
asking, but the sandbox bounds what they can reach, so skipping the prompt costs
little. Anything that needs to leave the sandbox still asks, `deny` rules still
block, and a specific `ask` rule still asks.

</details>

---

**Q5.** The sandbox blocks a step you need. What are the two right fixes?

<details>
<summary>Answer</summary>

An allowlist entry for exactly that path or host, or a vetted operation, a
small reviewed command that does that one step. `isolated-setup-doctor` and the
sandbox troubleshooting page name the fix for common cases. Disabling the
sandbox is never the fix: it opens the step for anything else that runs.

</details>

---

## Summary

A maintainer's agent reads text from strangers while working with the
maintainer's own powers, so a single injected instruction can act in their
name. Safe skills are the first line of defence; the setup is the second.

The secure setup has layers, and each stops a different problem: the clean
environment removes tokens, the sandbox fences files and network, the guard
refuses known bad command shapes, permission rules refuse or ask, and your
approval covers every public write. None of them stops everything, which is why
they are installed together.

The permission mode is separate from the sandbox. Sandbox with auto-allow is
the recommended day-to-day mode. Skipping permissions is strongly discouraged:
`deny` and explicit `ask` rules survive, but everything no rule names runs at
once, and the Codex and per-call variants remove the sandbox as well. When the
sandbox blocks a real need, fix it with an allowlist entry or a vetted
operation, never a bypass.

---

## Next

This is the final numbered lesson in the module. With all twelve lessons
complete, you can write safe skills and run them on a setup that limits the
damage when something goes wrong.

The **[hands-on lab](../tutorials.md)** is the natural continuation: build a
small skill end to end, give it an eval suite, and run it. For the how-to of
installing and checking the secure setup, use the
**[quick-start security page](../../quick-start/security.md)**.

For the instructor/facilitator view of the whole module, see the
**[facilitator guide](instructor-guide.md)**.

---

## Licence

Apache License 2.0 (PRINCIPLE 18). Pages written with help from AI carry a
`Generated-by:` note in their commit message following ASF Generative Tooling
Guidance.
