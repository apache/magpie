<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Hardening guide: a paced, explained path through hardening](#hardening-guide-a-paced-explained-path-through-hardening)
  - [When to use it](#when-to-use-it)
  - [The flow](#the-flow)
  - [Pausing and resuming](#pausing-and-resuming)
  - [Where progress is saved](#where-progress-is-saved)
  - [What it will not do](#what-it-will-not-do)
  - [Related](#related)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Hardening guide: a paced, explained path through hardening

The [`hardening-guide`](../../plugins/magpie-repo-health/skills/hardening-guide/SKILL.md) skill (experimental) takes a maintainer through repository hardening one measure at a time.
It explains what each measure is, what it protects, what happens if it is skipped and what can break when it is turned on, at the depth the maintainer chooses.
It can be paused at any question and picked up in a later session.

## When to use it

| You want to | Use |
|---|---|
| Learn what the measures mean, and be walked through them at your own pace | `hardening-guide` |
| See the whole table of PASS and GAP results once, as an experienced maintainer | [`hardening-audit`](../../plugins/magpie-repo-health/skills/hardening-audit/SKILL.md) |
| Apply measures you have already picked from an audit | [`hardening-apply`](../../plugins/magpie-repo-health/skills/hardening-apply/SKILL.md) |

The guide does not replace the other two.
It runs the audit for you and hands each measure you choose to `hardening-apply`, so every check and every change is the one those skills already make, with their confirmations.

## The flow

1. **How much explanation.** *New to this*, *some experience* (you pick the terms you already know) or *familiar*.
   You can ask for more or less at any question.
2. **Why harden.** A short primer: shown for *new to this*, offered for *some experience* and skipped for *familiar*.
3. **What kind of repository.** The guide infers the project type and a target level from what the repository shows, and you confirm or correct them.
   See [Hardening levels](hardening-levels.md).
4. **Audit.** The same checks as `hardening-audit`.
5. **Plan.** The open measures within your target level, ordered by priority.
   You can move measures to "later" or pull one in.
6. **Walk the plan.** For each measure: the explanation, how the change is made for your repository, then *do it now*, *skip for now*, *opt out*, *explain more* or *pause here*.
   *Do it now* runs `hardening-apply` for that measure.
7. **Wrap up.** What was done, what waits on someone else, what was skipped, and a suggestion to re-run the guide once the pull requests merge so the measures can be verified.

A measure counts as verified only when a later audit reads it as PASS.

## Pausing and resuming

Every question from the first one on offers *Pause here*, and "pause" or "stop" works at any time.
The guide saves the session, shows what is done, what is in flight and the next measure, and says how to resume.
A pause in the middle of `hardening-apply` keeps what apply already did, such as a local commit or a drafted pull request.

To resume, run the guide again in the same checkout.
It offers *resume*, *start over* (which keeps your learning choice) or *discard*.
Before it continues, it re-runs the audit and reconciles the saved plan: a measure fixed in the meantime becomes verified, a verified one that broke again returns to pending, and new gaps within your target are added and flagged.

## Where progress is saved

The session lives in the `hardening_guide` block of `repo-health-state.json` in your personal layer, which is gitignored and readable only by you.
It holds no secret, token or setting value.
At your first pause in an agent with a memory store that follows you across machines, the guide can also add a one-line reminder that a paused hardening session exists;
[where progress is saved](../../plugins/magpie-repo-health/skills/hardening-guide/learn/where-progress-is-saved.md) compares the two and is what the guide shows before it asks.
The reminder carries no measure, result or plan.

The commands that keep the session are in [`tools/repo-hardening`](../../tools/repo-hardening/README.md#guided-sessions).

## What it will not do

- Change a file, setting or configuration itself: only `hardening-apply` does, after its own confirmations.
- Write `repo-health-config.md`: where a line belongs there, the guide shows it and you add it.
- Show Apache-specific wording outside the `asf` management profile.

## Related

- [Repository health](README.md#hardening-guide-experimental): the family overview.
- [Hardening levels](hardening-levels.md): the priority levels and project types behind the plan.
- [Repository hardening design](../designs/2026-12-12-repo-hardening.md) and [hardening guide design](../designs/2026-12-21-hardening-guide.md).
- [Spec](../../tools/spec-loop/specs/repo-hardening.md).
